"""Persist dependency-bound route estimates without holding a transaction over I/O."""

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from app.db.sqlite import Database
from app.models.routes import RouteEstimateRecord
from app.models.shortlist import ListingEntryRecord, ListingInputRecord, TripRecord
from app.repositories.review import ReviewRepository, review_state
from app.repositories.shortlist import ShortlistRepository
from app.schemas.listing import ListingSnapshot, RouteEstimate
from app.schemas.routing import (
    DestinationCandidates, DestinationCandidateRequest, RouteEstimateOutcome,
    RouteEstimatesRequest, RouteEstimatesResult,
)
from app.schemas.trip import Coordinates, Destination, TripCreate
from app.services.routing import HeiGITRoutingProvider, RoutingProblem
from app.services.shortlist import ServiceError

PROVIDER_NAME = "heigit-openrouteservice"


@dataclass(frozen=True)
class RouteOrigin:
    entry_id: UUID
    coordinates: Coordinates | None
    reason: str | None
    snapshot_id: int | None


@dataclass(frozen=True)
class RouteBasis:
    revision: int
    destination: Destination
    origins: tuple[RouteOrigin, ...]


class RouteService:
    def __init__(self, database: Database, provider: HeiGITRoutingProvider):
        self.database = database
        self.provider = provider

    def destination_candidates(self, trip_id: UUID, request: DestinationCandidateRequest) -> DestinationCandidates:
        with self.database.transaction() as session:
            self._trip(ShortlistRepository(session), trip_id)
        try:
            candidates, issues = self.provider.candidates(request.label)
        except RoutingProblem as error:
            raise provider_error(error.code) from None
        return DestinationCandidates.model_validate({"candidates": candidates, "issues": issues})

    def estimate(self, trip_id: UUID, request: RouteEstimatesRequest) -> RouteEstimatesResult:
        basis = self._capture_basis(trip_id, request)
        routable = [origin for origin in basis.origins if origin.coordinates is not None]
        matrix: list[tuple[object, object] | None] = []
        malformed_rows: list[int] = []
        provider_failure = None
        if routable:
            try:
                matrix, malformed_rows = self.provider.matrix(
                    [origin.coordinates for origin in routable if origin.coordinates is not None],
                    basis.destination.coordinates,
                )
            except RoutingProblem as error:
                provider_failure = error.code
        now = datetime.now(timezone.utc)
        route_by_id = {}
        outcomes = []
        matrix_index = 0
        for origin in basis.origins:
            if origin.coordinates is None:
                outcomes.append(RouteEstimateOutcome(
                    listing_id=origin.entry_id, state="unavailable", reason=origin.reason,
                ))
                continue
            cell = matrix[matrix_index] if matrix_index < len(matrix) else None
            malformed_cell = matrix_index in malformed_rows
            matrix_index += 1
            if provider_failure:
                outcomes.append(RouteEstimateOutcome(
                    listing_id=origin.entry_id, state="unavailable", reason=provider_failure,
                ))
                continue
            if cell is None:
                outcomes.append(RouteEstimateOutcome(
                    listing_id=origin.entry_id, state="unavailable",
                    reason="provider_response_invalid" if malformed_cell else "unroutable",
                ))
                continue
            minutes, km = cell
            route = RouteEstimate(
                state="available", minutes=minutes, km=km, origin=origin.coordinates,
                destination=basis.destination.coordinates, provider=PROVIDER_NAME, retrieved_at=now,
            )
            route_by_id[origin.entry_id] = route
            outcomes.append(RouteEstimateOutcome(
                listing_id=origin.entry_id, state="available", minutes=route.minutes, km=route.km,
                precision=estimate_precision(origin.coordinates, basis.destination.coordinates),
                provider=route.provider, retrieved_at=route.retrieved_at,
            ))
        self._persist_result(trip_id, basis, route_by_id)
        return RouteEstimatesResult(revision=basis.revision, outcomes=outcomes)

    def routes_for_compare(self, trip_id: UUID, entries: list[ListingEntryRecord],
                           snapshots: dict[UUID, ListingSnapshot | None]) -> dict[UUID, RouteEstimate]:
        """Return only stored estimates whose dependency coordinates remain current."""
        routes = {}
        with self.database.transaction() as session:
            trip = self._trip(ShortlistRepository(session), trip_id)
            req = TripCreate.model_validate(trip.requirements)
            destination = req.target_destination
            for entry in entries:
                record = session.get(RouteEstimateRecord, entry.id)
                if record is None:
                    continue
                route = RouteEstimate.model_validate(record.estimate)
                snapshot = snapshots.get(entry.id)
                current_origin = self._supported_coordinates(snapshot)
                if (destination is not None and destination.confirmed_by_user
                        and destination.coordinates is not None and current_origin is not None
                        and route.state == "available" and route.origin == current_origin
                        and route.destination == destination.coordinates):
                    routes[entry.id] = route
                else:
                    routes[entry.id] = route.model_copy(update={"state": "stale"})
        return routes

    def _capture_basis(self, trip_id: UUID, request: RouteEstimatesRequest) -> RouteBasis:
        with self.database.transaction() as session:
            repo = ShortlistRepository(session)
            trip = self._trip(repo, trip_id, request.expected_revision)
            requirements = TripCreate.model_validate(trip.requirements)
            destination = requirements.target_destination
            if (destination is None or not destination.confirmed_by_user or destination.coordinates is None
                    or requirements.target_driving_minutes is None):
                raise ServiceError(
                    409, "ROUTE_DESTINATION_REQUIRED",
                    "Save a confirmed destination and driving target before requesting routes.",
                    revision=trip.revision, recovery=("confirm_destination", "set_driving_target"),
                )
            current_entries = repo.entries(trip_id)
            if not current_entries:
                raise ServiceError(409, "SHORTLIST_REQUIRED", "Save listing URLs before requesting routes.",
                                   revision=trip.revision, recovery=("save_shortlist",))
            if request.listing_ids is None:
                selected = current_entries
            else:
                by_id = {entry.id: entry for entry in current_entries}
                missing = [item for item in request.listing_ids if item not in by_id]
                if missing:
                    raise ServiceError(404, "LISTING_NOT_FOUND", "A requested listing was not found in this trip.")
                selected = [by_id[item] for item in request.listing_ids]
            review_repo = ReviewRepository(session)
            origins = []
            for entry in selected:
                source = repo.latest_input(entry.id)
                snapshot_record = review_repo.latest(entry.id)
                if review_state(source, snapshot_record) != "complete" or snapshot_record is None:
                    origins.append(RouteOrigin(entry.id, None, "review_required", None))
                    continue
                snapshot = snapshot_record.snapshot()
                coordinates = self._supported_coordinates(snapshot)
                if coordinates is None:
                    origins.append(RouteOrigin(entry.id, None, "coordinates_missing", snapshot_record.revision))
                else:
                    origins.append(RouteOrigin(entry.id, coordinates, None, snapshot_record.revision))
            return RouteBasis(trip.revision, destination, tuple(origins))

    def _persist_result(self, trip_id: UUID, basis: RouteBasis,
                        estimates: dict[UUID, RouteEstimate]) -> None:
        with self.database.transaction(write=True) as session:
            repo = ShortlistRepository(session)
            trip = repo.trip(trip_id)
            if trip is None or trip.revision != basis.revision:
                raise ServiceError(
                    409, "ROUTE_BASIS_CHANGED", "Trip requirements changed while routes were loading; reload and retry.",
                    revision=trip.revision if trip else None, recovery=("reload", "retry_routes"),
                )
            req = TripCreate.model_validate(trip.requirements)
            if req.target_destination != basis.destination:
                raise ServiceError(409, "ROUTE_BASIS_CHANGED", "Destination changed while routes were loading.",
                                   revision=trip.revision, recovery=("reload", "retry_routes"))
            reviews = ReviewRepository(session)
            for origin in basis.origins:
                entry = repo.entry(trip_id, origin.entry_id)
                snapshot_record = reviews.latest(origin.entry_id)
                latest_input = repo.latest_input(origin.entry_id)
                latest = (
                    snapshot_record.snapshot()
                    if snapshot_record is not None and latest_input is not None
                    and snapshot_record.input_id == latest_input.id else None
                )
                coordinates = self._supported_coordinates(latest)
                current_revision = snapshot_record.revision if snapshot_record is not None and latest is not None else None
                if entry is None or current_revision != origin.snapshot_id or coordinates != origin.coordinates:
                    raise ServiceError(
                        409, "ROUTE_BASIS_CHANGED", "Listing review or coordinates changed while routes were loading.",
                        revision=trip.revision, recovery=("reload", "retry_routes"),
                    )
            for entry_id, estimate in estimates.items():
                record = session.get(RouteEstimateRecord, entry_id)
                if record is None:
                    session.add(RouteEstimateRecord(
                        entry_id=entry_id, estimate=estimate.model_dump(mode="json"),
                    ))
                else:
                    record.estimate = estimate.model_dump(mode="json")

    @staticmethod
    def _supported_coordinates(snapshot: ListingSnapshot | None) -> Coordinates | None:
        if snapshot is None or not snapshot.current_review or not snapshot.coordinates.usable:
            return None
        return snapshot.coordinates.value

    @staticmethod
    def _trip(repo: ShortlistRepository, trip_id: UUID, revision: int | None = None) -> TripRecord:
        trip = repo.trip(trip_id)
        if trip is None:
            raise ServiceError(404, "TRIP_NOT_FOUND", "Trip not found.")
        if revision is not None and trip.revision != revision:
            raise ServiceError(409, "STALE_REVISION", "Reload before requesting routes.", revision=trip.revision,
                               fields=("expected_revision",), recovery=("reload",))
        return trip


def provider_error(code: str) -> ServiceError:
    messages = {
        "provider_disabled": "Driving is disabled. Enable routing in the backend settings and restart the server.",
        "provider_not_configured": "The backend is missing its HeiGIT key. Add the key and restart the server.",
        "provider_access_denied": "HeiGIT denied access. Check the routing key and account permissions.",
        "provider_quota_exceeded": "The routing request limit was reached. Try again later.",
    }
    return ServiceError(
        503, code, messages.get(code, "The travel estimate provider is unavailable."),
        recovery=("retry_later",),
    )


def estimate_precision(origin: Coordinates, destination: Coordinates) -> str:
    precisions = {origin.precision, destination.precision}
    if "unknown" in precisions:
        return "unknown"
    if "approximate" in precisions:
        return "approximate"
    return "exact"
