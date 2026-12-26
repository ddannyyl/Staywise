"""Queries for extraction attempts and independently persisted drafts."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.extraction import ExtractionAttemptRecord, ExtractionDraftRecord
from app.models.shortlist import ListingInputRecord


class ExtractionRepository:
    def __init__(self, session: Session):
        self.session = session

    def source(self, entry_id: UUID, revision: int) -> ListingInputRecord | None:
        return self.session.scalar(
            select(ListingInputRecord).where(
                ListingInputRecord.entry_id == entry_id, ListingInputRecord.revision == revision,
            )
        )

    def attempt(self, attempt_id: UUID) -> ExtractionAttemptRecord | None:
        return self.session.scalar(select(ExtractionAttemptRecord).where(ExtractionAttemptRecord.id == attempt_id))

    def active_attempt(self, entry_id: UUID) -> ExtractionAttemptRecord | None:
        return self.session.scalar(
            select(ExtractionAttemptRecord)
            .join(ListingInputRecord, ListingInputRecord.id == ExtractionAttemptRecord.input_id)
            .where(ListingInputRecord.entry_id == entry_id, ExtractionAttemptRecord.state == "running")
        )

    def latest_attempt(self, input_id: UUID) -> ExtractionAttemptRecord | None:
        return self.session.scalar(
            select(ExtractionAttemptRecord).where(ExtractionAttemptRecord.input_id == input_id)
            .order_by(ExtractionAttemptRecord.sequence.desc()).limit(1)
        )

    def latest_draft(self, input_id: UUID) -> ExtractionDraftRecord | None:
        return self.session.scalar(
            select(ExtractionDraftRecord)
            .join(ExtractionAttemptRecord, ExtractionAttemptRecord.id == ExtractionDraftRecord.attempt_id)
            .where(ExtractionAttemptRecord.input_id == input_id)
            .order_by(ExtractionAttemptRecord.sequence.desc()).limit(1)
        )

    def state(self, input_id: UUID) -> str:
        attempt = self.latest_attempt(input_id)
        return attempt.effective_state if attempt else "not_requested"
