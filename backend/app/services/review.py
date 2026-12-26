"""Persist review and preferences and compare from a consistent saved basis."""

from dataclasses import dataclass
from uuid import UUID

from app.db.sqlite import Database
from app.domain.constraints import compare_listings
from app.domain.validation import amenity_union, missing_selected_amenities, validate_selection
from app.models.review import ListingSnapshotRecord
from app.models.shortlist import ListingEntryRecord, ListingInputRecord, TripRecord
from app.repositories.extraction import ExtractionRepository
from app.repositories.review import ReviewRepository, review_state
from app.repositories.shortlist import ShortlistRepository
from app.schemas.comparison import ComparisonResult
from app.schemas.listing import ExtractionDraft, ListingFacts, ListingSnapshot
from app.schemas.review import (
    AmenityOption, PreferencesView, PreferenceSuggestionRequest, PreferenceSuggestionView,
    ReviewRequest, ReviewView,
)
from app.schemas.shortlist import AmenitySelection
from app.schemas.trip import TripCreate
from app.services.gemini import ExtractionProblem, GeminiExtractor
from app.services.preference_suggestions import suggest_amenities, suggestion_failure
from app.services.routes import RouteService
from app.services.review_facts import apply_review
from app.services.shortlist import ServiceError, utc_now


@dataclass
class EntryReview:
    entry: ListingEntryRecord
    source: ListingInputRecord | None
    reviewed: ListingSnapshotRecord | None

    @property
    def current_snapshot(self) -> ListingSnapshot | None:
        if review_state(self.source, self.reviewed) == "complete":
            return self.reviewed.snapshot()
        return None

    def view(self, revision: int) -> ReviewView:
        state = review_state(self.source, self.reviewed)
        return ReviewView(
            revision=revision, listing_id=self.entry.id,
            input_id=self.source.id if self.source else None,
            input_revision=self.source.revision if self.source else None,
            review_state=state,
            snapshot=self.reviewed.snapshot(stale=state == "stale") if self.reviewed else None,
            reviewed_at=self.reviewed.timestamp if self.reviewed else None,
            draft_attempt_id=self.reviewed.draft_attempt_id if self.reviewed else None,
        )


class ReviewService:
    def __init__(self, database: Database, extractor: GeminiExtractor, route_service: RouteService | None = None):
        self.database = database
        self.extractor = extractor
        self.route_service = route_service

    def read_facts(self, trip_id: UUID, listing_id: UUID) -> ReviewView:
        with self.database.transaction() as session:
            shortlist = ShortlistRepository(session)
            trip = require_trip(shortlist, trip_id)
            return require_entry_review(shortlist, trip_id, listing_id).view(trip.revision)

    def save_facts(self, trip_id: UUID, listing_id: UUID, request: ReviewRequest) -> ReviewView:
        with self.database.transaction(write=True) as session:
            shortlist = ShortlistRepository(session)
            trip = require_trip(shortlist, trip_id, request.expected_revision)
            row = require_entry_review(shortlist, trip_id, listing_id)
            if row.source is None:
                raise ServiceError(
                    409, "LISTING_INPUT_REQUIRED", "Save listing input before reviewing facts.",
                    revision=trip.revision, recovery=("paste_text",),
                )
            if row.source.revision != request.expected_input_revision:
                raise ServiceError(
                    409, "STALE_INPUT_REVISION", "Reload the current listing input before saving review.",
                    revision=trip.revision, fields=("expected_input_revision",), recovery=("reload",),
                )
            candidates = review_candidates(
                ExtractionRepository(session), row.source, request.draft_attempt_id, trip.revision,
            )
            previous = row.reviewed
            prior_revision = previous.revision if previous else 0
            current = previous.facts if previous is not None and previous.input_id == row.source.id else None
            reviewed_at = utc_now()
            facts = apply_review(
                request, row.source.source_input(), current_facts=current or {}, candidates=candidates,
                prior_revision=prior_revision, reviewed_at=reviewed_at,
            )
            if current is None or facts != current:
                row.reviewed = ListingSnapshotRecord(
                    entry_id=row.entry.id, revision=prior_revision + 1,
                    input_id=row.source.id, input_revision=row.source.revision,
                    facts=facts, reviewed_at=reviewed_at.isoformat(), draft_attempt_id=request.draft_attempt_id,
                )
                session.add(row.reviewed)
                trip.revision += 1
            return row.view(trip.revision)

    def read_preferences(self, trip_id: UUID) -> PreferencesView:
        with self.database.transaction() as session:
            shortlist = ShortlistRepository(session)
            trip = require_trip(shortlist, trip_id)
            return preferences_view(shortlist, trip)

    def save_preferences(self, trip_id: UUID, request: AmenitySelection) -> PreferencesView:
        with self.database.transaction(write=True) as session:
            shortlist = ShortlistRepository(session)
            trip = require_trip(shortlist, trip_id, request.expected_revision)
            require_union_revision(trip, request.union_revision)
            current = preferences_view(shortlist, trip)
            selected = set(current.valued_amenities)
            additions = set(request.valued_amenities) - selected
            if additions and not current.review_complete:
                raise incomplete_review(trip)
            try:
                # Saved choices can be retained even if their source disappears.
                allowed = sorted(selected | {option.id for option in current.amenities})
                validate_selection(request, allowed, current_union_revision=current.union_revision)
            except ValueError as error:
                raise ServiceError(422, "INVALID_AMENITY_SELECTION", str(error), fields=("valued_amenities",)) from None
            if set(request.valued_amenities) != selected:
                trip.requirements = {**trip.requirements, "valued_amenities": sorted(request.valued_amenities)}
                trip.revision += 1
                return preferences_view(shortlist, trip)
            return current

    def parse_preferences(self, trip_id: UUID, request: PreferenceSuggestionRequest) -> PreferenceSuggestionView:
        with self.database.transaction() as session:
            shortlist = ShortlistRepository(session)
            trip = require_trip(shortlist, trip_id, request.expected_revision)
            require_union_revision(trip, request.union_revision)
            current = preferences_view(shortlist, trip)
            if not current.review_complete:
                raise incomplete_review(trip)

        matches = []
        failure = None
        if current.amenities:
            try:
                matches = suggest_amenities(self.extractor, request.text, current.amenities)
            except ExtractionProblem as problem:
                failure = suggestion_failure(problem)
            with self.database.transaction() as session:
                require_trip(ShortlistRepository(session), trip_id, current.revision)
        return PreferenceSuggestionView(
            revision=current.revision, union_revision=current.union_revision,
            suggested_amenities=matches, failure=failure,
        )

    def compare(self, trip_id: UUID) -> ComparisonResult:
        with self.database.transaction() as session:
            shortlist = ShortlistRepository(session)
            trip = require_trip(shortlist, trip_id)
            rows = shortlist_reviews(shortlist, trip_id)
            if not rows:
                raise ServiceError(
                    409, "SHORTLIST_REQUIRED", "Save a shortlist before comparing listings.",
                    revision=trip.revision, recovery=("save_shortlist",),
                )
            snapshots = {}
            original_urls = {}
            for row in rows:
                snapshots[row.entry.id] = row.current_snapshot or ListingSnapshot(
                    input_id=row.source.id if row.source else None,
                    input_revision=row.source.revision if row.source else 1,
                    review_state=review_state(row.source, row.reviewed),
                )
                original_urls[row.entry.id] = row.entry.original_url
            routes = self.route_service.routes_for_compare(
                trip_id, [row.entry for row in rows], snapshots,
            ) if self.route_service is not None else {}
            result = compare_listings(
                trip_id, TripCreate.model_validate(trip.requirements), snapshots,
                basis_revision=trip.revision, original_urls=original_urls, routes=routes,
            )
            for listing in result.listings:
                if not snapshots[listing.listing_id].current_review:
                    listing.snapshot_revision = None
            return result


def require_trip(repo: ShortlistRepository, trip_id: UUID, revision: int | None = None) -> TripRecord:
    trip = repo.trip(trip_id)
    if trip is None:
        raise ServiceError(404, "TRIP_NOT_FOUND", "Trip not found.")
    if revision is not None and revision != trip.revision:
        raise ServiceError(
            409, "STALE_REVISION", "Reload before applying or using changes.",
            revision=trip.revision, fields=("expected_revision",), recovery=("reload",),
        )
    return trip


def require_entry_review(repo: ShortlistRepository, trip_id: UUID, listing_id: UUID) -> EntryReview:
    entry = repo.entry(trip_id, listing_id)
    if entry is None:
        raise ServiceError(404, "LISTING_NOT_FOUND", "Listing not found in this trip.")
    return EntryReview(entry, repo.latest_input(entry.id), ReviewRepository(repo.session).latest(entry.id))


def shortlist_reviews(repo: ShortlistRepository, trip_id: UUID) -> list[EntryReview]:
    reviews = ReviewRepository(repo.session)
    return [EntryReview(entry, repo.latest_input(entry.id), reviews.latest(entry.id)) for entry in repo.entries(trip_id)]


def review_candidates(
    repo: ExtractionRepository, source: ListingInputRecord, draft_attempt_id: UUID | None, revision: int,
) -> ListingFacts | None:
    if draft_attempt_id is None:
        return source.fact_candidates()
    stored = repo.latest_draft(source.id)
    if stored is not None and stored.attempt_id == draft_attempt_id:
        draft = ExtractionDraft.model_validate(stored.draft)
        if draft.input_id == source.id and draft.input_revision == source.revision:
            return draft.facts
    raise ServiceError(
        409, "STALE_DRAFT", "Reload and verify the latest draft for this listing input before saving.",
        revision=revision, fields=("draft_attempt_id",), recovery=("reload", "manual_review"),
    )


def preferences_view(repo: ShortlistRepository, trip: TripRecord) -> PreferencesView:
    rows = shortlist_reviews(repo, trip.id)
    snapshots = [snapshot for row in rows if (snapshot := row.current_snapshot) is not None]
    review_complete = bool(rows) and len(snapshots) == len(rows)
    union = amenity_union(snapshots)
    labels: dict[str, str] = {}
    for snapshot in snapshots:
        for concept, observation in snapshot.amenities.items():
            label = observation.source_wording
            if (
                label and observation.state in {"present", "absent", "conditional"} and observation.supported
                and (observation.input_id is None or observation.input_id == snapshot.input_id)
            ):
                labels[concept] = min(label, labels.get(concept, label))
    selected = trip.requirements["valued_amenities"]
    return PreferencesView(
        revision=trip.revision, union_revision=trip.revision, review_complete=review_complete,
        amenities=[AmenityOption(id=concept, label=labels.get(concept, concept)) for concept in union],
        valued_amenities=selected,
        missing_selected_amenities=missing_selected_amenities(selected, union) if review_complete else [],
        optional_preferences_text=trip.requirements["optional_preferences_text"],
    )


def require_union_revision(trip: TripRecord, revision: int) -> None:
    if revision != trip.revision:
        raise ServiceError(
            409, "STALE_UNION", "Reload the reviewed amenity union before continuing.",
            revision=trip.revision, fields=("union_revision",), recovery=("reload",),
        )


def incomplete_review(trip: TripRecord) -> ServiceError:
    return ServiceError(
        409, "AMENITY_REVIEW_REQUIRED", "Review the current input for every shortlist entry before adding amenities.",
        revision=trip.revision, recovery=("review_listings",),
    )
