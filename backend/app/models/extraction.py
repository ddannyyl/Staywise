"""Persistence records for extraction attempts and their unreviewed drafts."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import JSON, ForeignKey, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.shortlist import Base

# A crashed worker leaves a recoverable attempt. Expiration never starts a call.
ATTEMPT_LEASE = timedelta(minutes=1)


class ExtractionAttemptRecord(Base):
    __tablename__ = "extraction_attempts"

    sequence: Mapped[int] = mapped_column(primary_key=True)
    id: Mapped[UUID] = mapped_column(Uuid, unique=True, default=uuid4)
    input_id: Mapped[UUID] = mapped_column(ForeignKey("listing_inputs.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[str]
    finished_at: Mapped[str | None]
    state: Mapped[str]
    failure_code: Mapped[str | None]

    def expired(self) -> bool:
        return (
            self.state == "running"
            and datetime.now(timezone.utc) - datetime.fromisoformat(self.started_at) >= ATTEMPT_LEASE
        )

    @property
    def effective_state(self) -> str:
        return "failed" if self.expired() else self.state


class ExtractionDraftRecord(Base):
    __tablename__ = "extraction_drafts"

    attempt_id: Mapped[UUID] = mapped_column(
        ForeignKey("extraction_attempts.id", ondelete="CASCADE"), primary_key=True,
    )
    draft: Mapped[dict] = mapped_column(JSON)
