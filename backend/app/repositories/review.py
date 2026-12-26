"""Reviewed snapshot reads within the caller's SQLite transaction."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.review import ListingSnapshotRecord
from app.models.shortlist import ListingInputRecord
from app.schemas.review import ReviewState


def review_state(source: ListingInputRecord | None, snapshot: ListingSnapshotRecord | None) -> ReviewState:
    if source is None:
        return "not_ready"
    if snapshot is None:
        return "required"
    return "complete" if snapshot.input_id == source.id else "stale"


class ReviewRepository:
    def __init__(self, session: Session):
        self.session = session

    def latest(self, entry_id: UUID) -> ListingSnapshotRecord | None:
        return self.session.scalar(
            select(ListingSnapshotRecord).where(ListingSnapshotRecord.entry_id == entry_id)
            .order_by(ListingSnapshotRecord.revision.desc()).limit(1)
        )

    def state(self, entry_id: UUID, source: ListingInputRecord | None) -> ReviewState:
        return review_state(source, self.latest(entry_id)) if source else "not_ready"
