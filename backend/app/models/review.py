"""Append-only listing review revisions."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.models.shortlist import Base
from app.schemas.listing import ListingSnapshot


class ListingSnapshotRecord(Base):
    __tablename__ = "listing_snapshots"

    entry_id: Mapped[UUID] = mapped_column(
        ForeignKey("listing_entries.id", ondelete="CASCADE"), primary_key=True,
    )
    revision: Mapped[int] = mapped_column(primary_key=True)
    input_id: Mapped[UUID] = mapped_column(ForeignKey("listing_inputs.id", ondelete="CASCADE"))
    input_revision: Mapped[int]
    draft_attempt_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("extraction_drafts.attempt_id", ondelete="SET NULL"),
    )
    reviewed_at: Mapped[str]
    facts: Mapped[dict] = mapped_column(JSON)

    def snapshot(self, *, stale: bool = False) -> ListingSnapshot:
        return ListingSnapshot.model_validate({
            **self.facts,
            "input_id": self.input_id,
            "input_revision": self.input_revision,
            "reviewed_input_revision": self.input_revision,
            "snapshot_revision": self.revision,
            "review_state": "stale" if stale else "complete",
        })

    @property
    def timestamp(self) -> datetime:
        return datetime.fromisoformat(self.reviewed_at)
