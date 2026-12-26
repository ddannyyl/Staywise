"""Trip workflow and per-entry input, with provider work between transactions."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.db.sqlite import Database
from app.models.shortlist import ImportAttemptRecord, ListingEntryRecord, TripRecord
from app.repositories.extraction import ExtractionRepository
from app.repositories.review import ReviewRepository
from app.repositories.shortlist import ShortlistRepository
from app.schemas.listing import ListingInput
from app.schemas.shortlist import ListingURL, ShortlistReplace
from app.schemas.trip import TripCreate
from app.services.apify import ApifyImporter, ImportProblem, RemoteRun, quote_context
from app.services.apify_facts import NormalizedImport, normalize_import

ATTEMPT_LEASE = timedelta(minutes=4)

MANUAL_FAILURES = {
    "APIFY_NOT_CONFIGURED": "Airbnb import is unavailable. Paste this listing's text.",
    "APIFY_FREE_USAGE_UNVERIFIED": "Free usage and restricted access could not be verified. Paste this listing's text.",
    "APIFY_FREE_LIMIT": "Apify free allowance is unavailable. Paste this listing's text.",
    "APIFY_ACCESS_DENIED": "Apify denied access. Paste this listing's text or check the server token.",
    "IMPORT_CONTEXT_UNRESOLVED": "Apify requires a current or future check-in, 1–16 adults, and up to 10 pets. Paste this listing's text.",
}

IMPORT_FAILURES = {
    **MANUAL_FAILURES,
    "APIFY_RATE_LIMIT": "Apify is rate limiting requests. Paste this listing's text or retry later.",
    "PROVIDER_UNAVAILABLE": "Apify could not finish the import. Paste this listing's text or retry later.",
    "PROVIDER_OUTPUT_INVALID": "Apify returned no usable facts for this listing. Paste this listing's text or retry later.",
    "PROVIDER_OUTPUT_TOO_LARGE": "The import exceeded the supported response size. Paste this listing's text.",
    "PROVIDER_OUTCOME_UNKNOWN": "Apify may have started a run. Paste this listing's text and check the provider console before retrying.",
    "IMPORT_INPUT_CHANGED": "The requirements or listing changed during import. The latest input was kept.",
}

RECOVERY = {
    "APIFY_NOT_CONFIGURED": ["check_provider_setup"],
    "APIFY_FREE_USAGE_UNVERIFIED": ["check_provider_setup"],
    "APIFY_ACCESS_DENIED": ["check_provider_setup"],
    "APIFY_FREE_LIMIT": ["retry_after_allowance_reset"],
    "APIFY_RATE_LIMIT": ["retry_later"],
    "PROVIDER_UNAVAILABLE": ["retry_later"],
    "PROVIDER_OUTPUT_INVALID": ["retry_later"],
    "PROVIDER_OUTCOME_UNKNOWN": ["check_provider_console"],
    "IMPORT_INPUT_CHANGED": ["reload", "retry_import"],
}


class ServiceError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *, revision: int | None = None,
        fields: tuple[str, ...] = (), recovery: tuple[str, ...] = (),
    ):
        self.status = status
        self.code = code
        self.message = message
        self.revision = revision
        self.fields = fields
        self.recovery = recovery


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def attempt_expired(attempt: ImportAttemptRecord) -> bool:
    return attempt.state == "running" and utc_now() - datetime.fromisoformat(attempt.started_at) > ATTEMPT_LEASE


class ShortlistService:
    def __init__(self, database: Database, importer: ApifyImporter):
        self.database = database
        self.importer = importer

    def create_trip(self, requirements: TripCreate) -> dict:
        self._check_amenities([], requirements.valued_amenities)
        with self.database.transaction(write=True) as session:
            trip = TripRecord(requirements=requirements.model_dump(mode="json"))
            session.add(trip)
            session.flush()
            return self._trip_view(ShortlistRepository(session), trip)

    def read_trip(self, trip_id: UUID) -> dict:
        with self.database.transaction() as session:
            repo = ShortlistRepository(session)
            return self._trip_view(repo, self._trip(repo, trip_id))

    def patch_trip(self, trip_id: UUID, expected_revision: int, changes: dict) -> dict:
        with self.database.transaction(write=True) as session:
            repo = ShortlistRepository(session)
            trip = self._trip(repo, trip_id, expected_revision)
            requirements = TripCreate.model_validate(trip.requirements | changes)
            self._check_amenities(trip.requirements["valued_amenities"], requirements.valued_amenities)
            updated = requirements.model_dump(mode="json")
            if updated != trip.requirements:
                trip.requirements = updated
                trip.revision += 1
            return self._trip_view(repo, trip)

    def delete_trip(self, trip_id: UUID, expected_revision: int) -> dict:
        with self.database.transaction(write=True) as session:
            repo = ShortlistRepository(session)
            trip = self._trip(repo, trip_id, expected_revision)
            attempts = repo.trip_attempts(trip_id)
            if any(attempt.state == "running" and not attempt_expired(attempt) for attempt in attempts):
                raise ServiceError(409, "IMPORT_IN_PROGRESS", "Wait for the import to finish, then retry.")
            remote_cleanup_incomplete = any(
                attempt.remote_cleanup_state in {"pending", "failed"} or attempt_expired(attempt)
                or (attempt.failure_code == "PROVIDER_OUTCOME_UNKNOWN" and attempt.run_id is None)
                for attempt in attempts
            )
            session.delete(trip)
            return {"trip_id": trip_id, "deleted": True, "remote_cleanup_incomplete": remote_cleanup_incomplete}

    def replace_shortlist(self, trip_id: UUID, request: ShortlistReplace) -> dict:
        urls = [ListingURL(original_url=url) for url in request.urls]
        with self.database.transaction(write=True) as session:
            repo = ShortlistRepository(session)
            trip = self._trip(repo, trip_id, request.expected_revision)
            if [entry.original_url for entry in repo.entries(trip_id)] != request.urls:
                repo.replace_entries(trip_id, urls)
                trip.revision += 1
            return self._trip_view(repo, trip)

    def read_listing(self, trip_id: UUID, entry_id: UUID) -> dict:
        with self.database.transaction() as session:
            repo = ShortlistRepository(session)
            trip = self._trip(repo, trip_id)
            entry = self._entry(repo, trip_id, entry_id)
            return self._listing_detail(repo, trip, entry)

    def save_text(self, trip_id: UUID, entry_id: UUID, expected_revision: int, text: str) -> dict:
        with self.database.transaction(write=True) as session:
            repo = ShortlistRepository(session)
            trip = self._trip(repo, trip_id, expected_revision)
            entry = self._entry(repo, trip_id, entry_id)
            previous_revision = self._input_revision(repo, entry_id)
            source = ListingInput(
                input_id=uuid4(), revision=(previous_revision or 0) + 1, source="pasted_text",
                text=text, sha256=sha256(text.encode("utf-8")).hexdigest(), captured_at=utc_now(),
            )
            repo.save_input(entry_id, source)
            trip.revision += 1
            return self._listing_detail(repo, trip, entry)

    def import_listing(self, trip_id: UUID, entry_id: UUID, expected_revision: int) -> dict:
        attempt, room_id = self._start_attempt(trip_id, entry_id, expected_revision)
        remote = None
        result = None
        failure = None
        try:
            try:
                remote = self.importer.start(room_id, attempt.request_context)
                self._record_run(attempt.id, remote)
                output = self.importer.fetch_result(remote)
                result = normalize_import(output, room_id, (attempt.input_revision or 0) + 1)
            except ImportProblem as error:
                failure = error.code
            except ValidationError:
                failure = "PROVIDER_OUTPUT_INVALID"
            self._finish_attempt(trip_id, entry_id, attempt.id, result, failure)
        finally:
            if remote is not None:
                deleted = self.importer.cleanup(remote.run_id)
                self._record_cleanup(attempt.id, deleted)
        return self.read_listing(trip_id, entry_id)

    def _start_attempt(self, trip_id: UUID, entry_id: UUID, expected_revision: int) -> tuple[ImportAttemptRecord, str]:
        with self.database.transaction(write=True) as session:
            repo = ShortlistRepository(session)
            trip = self._trip(repo, trip_id, expected_revision)
            entry = self._entry(repo, trip_id, entry_id)
            previous = repo.latest_attempt(entry_id)
            if previous and previous.state == "running" and not attempt_expired(previous):
                raise ServiceError(409, "IMPORT_IN_PROGRESS", "This listing already has an active import.")
            if repo.has_unresolved_run(entry_id):
                raise ServiceError(
                    409, "APIFY_PREVIOUS_RUN_UNRESOLVED",
                    "A previous Apify run or its cleanup is unresolved. Paste the listing text and check the Apify console.",
                    revision=trip.revision, recovery=("paste_text", "check_provider_console"),
                )
            if previous and attempt_expired(previous):
                previous.state = "failed"
                previous.failure_code = "PROVIDER_OUTCOME_UNKNOWN"
                previous.finished_at = utc_now().isoformat()
                if previous.remote_cleanup_state == "pending":
                    previous.remote_cleanup_state = "failed"
            attempt = ImportAttemptRecord(
                entry_id=entry_id, input_revision=self._input_revision(repo, entry_id),
                request_context=quote_context(TripCreate.model_validate(trip.requirements)),
                started_at=utc_now().isoformat(), state="running",
            )
            session.add(attempt)
            return attempt, entry.room_id

    def _record_run(self, attempt_id: UUID, remote: RemoteRun) -> None:
        with self.database.transaction(write=True) as session:
            attempt = session.get(ImportAttemptRecord, attempt_id)
            if attempt:
                attempt.run_id = remote.run_id
                attempt.build_id = remote.build_id
                attempt.remote_cleanup_state = "pending"

    def _finish_attempt(
        self, trip_id: UUID, entry_id: UUID, attempt_id: UUID,
        result: NormalizedImport | None, failure: str | None,
    ) -> None:
        with self.database.transaction(write=True) as session:
            repo = ShortlistRepository(session)
            attempt = session.get(ImportAttemptRecord, attempt_id)
            if attempt is None or attempt.state != "running":
                return
            if result is not None:
                trip = self._trip(repo, trip_id)
                requirements = TripCreate.model_validate(trip.requirements)
                if (
                    repo.entry(trip_id, entry_id) is None or quote_context(requirements) != attempt.request_context
                    or self._input_revision(repo, entry_id) != attempt.input_revision
                ):
                    failure = "IMPORT_INPUT_CHANGED"
                else:
                    repo.save_input(entry_id, result.source, result.facts, import_attempt_id=attempt.id)
                    trip.revision += 1
            attempt.finished_at = utc_now().isoformat()
            attempt.failure_code = failure
            if failure is None:
                attempt.state = "succeeded"
            else:
                attempt.state = "manual_input_required" if failure in MANUAL_FAILURES else "failed"

    def _record_cleanup(self, attempt_id: UUID, deleted: bool) -> None:
        with self.database.transaction(write=True) as session:
            attempt = session.get(ImportAttemptRecord, attempt_id)
            if attempt:
                attempt.remote_cleanup_state = "deleted" if deleted else "failed"
                if deleted:
                    attempt.run_id = None

    def _trip(self, repo: ShortlistRepository, trip_id: UUID, expected_revision: int | None = None) -> TripRecord:
        trip = repo.trip(trip_id)
        if trip is None:
            raise ServiceError(404, "TRIP_NOT_FOUND", "Trip not found.")
        if expected_revision is not None and trip.revision != expected_revision:
            raise ServiceError(
                409, "STALE_REVISION", "Reload before applying edits.", revision=trip.revision,
                fields=("expected_revision",), recovery=("reload", "review_changes", "resubmit"),
            )
        return trip

    def _entry(self, repo: ShortlistRepository, trip_id: UUID, entry_id: UUID) -> ListingEntryRecord:
        entry = repo.entry(trip_id, entry_id)
        if entry is None:
            raise ServiceError(404, "LISTING_NOT_FOUND", "Listing not found in this trip.")
        return entry

    def _check_amenities(self, previous: list[str], requested: list[str]) -> None:
        if requested != previous:
            raise ServiceError(
                422, "AMENITIES_REQUIRE_REVIEW", "Select amenities from the reviewed shortlist.",
                fields=("valued_amenities",),
            )

    def _input_revision(self, repo: ShortlistRepository, entry_id: UUID) -> int | None:
        record = repo.latest_input(entry_id)
        return record.revision if record else None

    def _trip_view(self, repo: ShortlistRepository, trip: TripRecord) -> dict:
        entries = [self._entry_view(repo, entry) for entry in repo.entries(trip.id)]
        return {
            "trip_id": trip.id, "revision": trip.revision, "requirements": trip.requirements,
            "shortlist_state": "saved" if entries else "not_set", "entries": entries,
        }

    def _listing_detail(self, repo: ShortlistRepository, trip: TripRecord, entry: ListingEntryRecord) -> dict:
        saved = repo.latest_input(entry.id)
        input_view = None
        if saved is not None:
            origin = repo.input_import_attempt(saved)
            input_view = {
                **saved.source_input().model_dump(),
                "import_attempt_id": origin.id if origin else None,
                "provider_build_id": origin.build_id if origin else None,
            }
        return {
            "revision": trip.revision, "entry": self._entry_view(repo, entry),
            "input": input_view,
            "imported_facts": saved.fact_candidates() if saved else None,
        }

    def _entry_view(self, repo: ShortlistRepository, entry: ListingEntryRecord) -> dict:
        saved = repo.latest_input(entry.id)
        attempt = repo.latest_attempt(entry.id)
        extraction_state = ExtractionRepository(repo.session).state(saved.id) if saved else "not_requested"
        review_state = ReviewRepository(repo.session).state(entry.id, saved)
        return {
            "listing_id": entry.id, "room_id": entry.room_id,
            "original_url": entry.original_url, "canonical_url": entry.canonical_url,
            "input_id": saved.id if saved else None, "input_revision": saved.revision if saved else None,
            "input_source": saved.source if saved else None,
            "input_state": "saved" if saved else "none", "extraction_state": extraction_state,
            "review_state": review_state,
            **self._import_view(attempt),
        }

    def _import_view(self, attempt: ImportAttemptRecord | None) -> dict:
        if attempt is None:
            return {"import_state": "not_requested", "remote_cleanup_state": "not_applicable"}
        expired = attempt_expired(attempt)
        code = "PROVIDER_OUTCOME_UNKNOWN" if expired else attempt.failure_code
        cleanup_state = attempt.remote_cleanup_state
        if expired and cleanup_state == "pending":
            cleanup_state = "failed"
        return {
            "import_state": "failed" if expired else attempt.state, "import_attempt_id": attempt.id,
            "provider_build_id": attempt.build_id, "import_started_at": attempt.started_at,
            "import_finished_at": attempt.finished_at, "remote_cleanup_state": cleanup_state,
            "failure": {
                "code": code, "message": IMPORT_FAILURES[code], "recovery": ["paste_text", *RECOVERY.get(code, [])],
            } if code else None,
        }
