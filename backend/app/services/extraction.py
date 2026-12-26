"""Run one explicit extraction outside SQLite transactions and persist its outcome."""

from uuid import UUID

from app.db.sqlite import Database
from app.models.extraction import ExtractionAttemptRecord, ExtractionDraftRecord
from app.repositories.extraction import ExtractionRepository
from app.repositories.shortlist import ShortlistRepository
from app.schemas.listing import ExtractionDraft, ListingInput
from app.services.extraction_facts import OUTPUT_SCHEMA, normalize_output
from app.services.gemini import ExtractionProblem, GeminiExtractor
from app.services.shortlist import ServiceError, utc_now

FAILURES = {
    "GEMINI_FREE_EXTRACTION_DISABLED": ("Gemini extraction is disabled on this server.", "check_provider_setup"),
    "GEMINI_NOT_CONFIGURED": ("Gemini credentials are unavailable.", "check_provider_setup"),
    "GEMINI_ACCESS_DENIED": ("Gemini credentials or model access are unavailable.", "check_provider_setup"),
    "GEMINI_RATE_LIMIT": ("Gemini's quota or rate limit was reached.", "retry_later"),
    "GEMINI_TIMEOUT": ("Gemini did not respond in time.", "retry_later"),
    "GEMINI_UNAVAILABLE": ("Gemini is temporarily unavailable.", "retry_later"),
    "GEMINI_REQUEST_REJECTED": ("Gemini rejected the extraction request.", "check_provider_setup"),
    "GEMINI_CONTENT_BLOCKED": ("Gemini could not process this content.", None),
    "GEMINI_OUTPUT_TOO_LARGE": ("Gemini exceeded the supported response size.", None),
    "GEMINI_OUTPUT_TRUNCATED": ("Gemini did not finish within the output limit.", None),
    "GEMINI_OUTPUT_INVALID": ("Gemini did not return valid listing facts.", "retry_extraction"),
    "GEMINI_EVIDENCE_INVALID": ("Gemini returned evidence that did not match the saved text.", "retry_extraction"),
    "EXTRACTION_ATTEMPT_EXPIRED": ("The extraction attempt expired.", "retry_extraction"),
    "EXTRACTION_INPUT_CHANGED": ("The listing or its saved input changed during extraction.", "reload"),
}

BLOCKED = {
    "GEMINI_FREE_EXTRACTION_DISABLED", "GEMINI_NOT_CONFIGURED", "GEMINI_ACCESS_DENIED", "GEMINI_RATE_LIMIT",
}


class ExtractionService:
    def __init__(self, database: Database, extractor: GeminiExtractor):
        self.database = database
        self.extractor = extractor

    def extract(
        self, trip_id: UUID, entry_id: UUID, expected_revision: int, expected_input_revision: int,
    ) -> dict:
        attempt_id, source = self._start(trip_id, entry_id, expected_revision, expected_input_revision)
        draft = None
        failure_code = None
        try:
            output = self.extractor.propose(source.text, OUTPUT_SCHEMA)
            draft = normalize_output(output, source)
        except ExtractionProblem as error:
            failure_code = error.code
        return self._finish(trip_id, entry_id, source, attempt_id, draft, failure_code)

    def read(self, trip_id: UUID, entry_id: UUID, input_revision: int) -> dict:
        with self.database.transaction() as session:
            shortlist = ShortlistRepository(session)
            repo = ExtractionRepository(session)
            trip = shortlist.trip(trip_id)
            if trip is None:
                raise ServiceError(404, "TRIP_NOT_FOUND", "Trip was not found.")
            if shortlist.entry(trip_id, entry_id) is None:
                raise ServiceError(404, "LISTING_NOT_FOUND", "Listing was not found in this shortlist.")
            saved = repo.source(entry_id, input_revision)
            if saved is None:
                raise ServiceError(404, "INPUT_NOT_FOUND", "This listing input revision was not found.")
            current = shortlist.latest_input(entry_id)
            return extraction_view(repo, trip.revision, entry_id, saved.id, saved.revision, current.id == saved.id)

    def _start(
        self, trip_id: UUID, entry_id: UUID, expected_revision: int, expected_input_revision: int,
    ) -> tuple[UUID, ListingInput]:
        with self.database.transaction(write=True) as session:
            shortlist = ShortlistRepository(session)
            repo = ExtractionRepository(session)
            trip = shortlist.trip(trip_id)
            if trip is None:
                raise ServiceError(404, "TRIP_NOT_FOUND", "Trip was not found.")
            if trip.revision != expected_revision:
                raise ServiceError(
                    409, "STALE_REVISION", "The trip has changed. Reload before retrying.",
                    revision=trip.revision, recovery=("reload",),
                )
            if shortlist.entry(trip_id, entry_id) is None:
                raise ServiceError(404, "LISTING_NOT_FOUND", "Listing was not found in this shortlist.")
            saved = shortlist.latest_input(entry_id)
            if saved and saved.revision != expected_input_revision:
                raise ServiceError(
                    409, "STALE_INPUT_REVISION", "The listing input has changed. Reload before retrying.",
                    revision=trip.revision, recovery=("reload",),
                )
            if saved is None or saved.source != "pasted_text":
                raise ServiceError(
                    409, "PASTED_INPUT_REQUIRED", "Save pasted listing text before requesting extraction.",
                    revision=trip.revision, recovery=("paste_text",),
                )
            active = repo.active_attempt(entry_id)
            if active:
                if not active.expired():
                    raise ServiceError(
                        409, "EXTRACTION_IN_PROGRESS", "An extraction attempt is already running for this listing.",
                        revision=trip.revision, recovery=("reload",),
                    )
                complete_attempt(active, "EXTRACTION_ATTEMPT_EXPIRED")
            attempt = ExtractionAttemptRecord(input_id=saved.id, started_at=utc_now().isoformat(), state="running")
            session.add(attempt)
            session.flush()
            return attempt.id, saved.source_input()

    def _finish(
        self, trip_id: UUID, entry_id: UUID, source: ListingInput, attempt_id: UUID,
        draft: ExtractionDraft | None, failure_code: str | None,
    ) -> dict:
        with self.database.transaction(write=True) as session:
            shortlist = ShortlistRepository(session)
            repo = ExtractionRepository(session)
            trip = shortlist.trip(trip_id)
            attempt = repo.attempt(attempt_id)
            if trip is None:
                raise ServiceError(404, "TRIP_NOT_FOUND", "Trip was deleted during extraction.")
            if attempt is None or attempt.state != "running":
                raise ServiceError(
                    409, "EXTRACTION_ATTEMPT_EXPIRED", "This attempt is no longer active.",
                    revision=trip.revision, recovery=("reload",),
                )
            entry = shortlist.entry(trip_id, entry_id)
            saved = shortlist.latest_input(entry_id) if entry else None
            if saved is None or saved.id != source.input_id:
                stale_code = "EXTRACTION_INPUT_CHANGED"
            elif attempt.expired():
                stale_code = "EXTRACTION_ATTEMPT_EXPIRED"
            else:
                stale_code = None
            complete_attempt(attempt, stale_code or failure_code)
            if stale_code is None:
                if draft is not None:
                    session.add(ExtractionDraftRecord(
                        attempt_id=attempt.id, draft=draft.model_dump(mode="json", exclude_defaults=True),
                    ))
                session.flush()
                return extraction_view(repo, trip.revision, entry_id, saved.id, saved.revision, True)
        # Save the terminal outcome for the old input before returning a conflict.
        message, action = FAILURES[stale_code]
        raise ServiceError(409, stale_code, message, revision=trip.revision, recovery=(action,))


def complete_attempt(attempt: ExtractionAttemptRecord, failure_code: str | None) -> None:
    attempt.finished_at = utc_now().isoformat()
    attempt.failure_code = failure_code
    if failure_code is None:
        attempt.state = "succeeded"
    else:
        attempt.state = "blocked" if failure_code in BLOCKED else "failed"


def extraction_view(
    repo: ExtractionRepository, trip_revision: int, entry_id: UUID, input_id: UUID,
    input_revision: int, current: bool,
) -> dict:
    attempt = repo.latest_attempt(input_id)
    draft = repo.latest_draft(input_id)
    state = "not_requested"
    details = None
    if attempt:
        expired = attempt.expired()
        state = "failed" if expired else attempt.state
        code = "EXTRACTION_ATTEMPT_EXPIRED" if expired else attempt.failure_code
        failure = None
        if code:
            message, action = FAILURES[code]
            recovery = ["manual_review"]
            if action:
                recovery.append(action)
            failure = {"code": code, "message": message, "recovery": recovery}
        details = {
            "attempt_id": attempt.id, "started_at": attempt.started_at, "finished_at": attempt.finished_at,
            "failure": failure,
        }
    return {
        "revision": trip_revision, "listing_id": entry_id, "input_id": input_id,
        "input_revision": input_revision, "is_current_input": current, "extraction_state": state,
        "attempt": details, "draft_attempt_id": draft.attempt_id if draft else None, "draft": draft.draft if draft else None,
    }
