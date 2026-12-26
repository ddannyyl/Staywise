"""Queries and mutations for one SQLite transaction."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.shortlist import (
    ImportAttemptRecord, ImportedInputRecord, ListingEntryRecord, ListingInputRecord, TripRecord,
)
from app.schemas.listing import ListingFacts, ListingInput
from app.schemas.shortlist import ListingURL


class ShortlistRepository:
    def __init__(self, session: Session):
        self.session = session

    def trip(self, trip_id: UUID) -> TripRecord | None:
        return self.session.get(TripRecord, trip_id)

    def entries(self, trip_id: UUID, *, include_removed: bool = False) -> list[ListingEntryRecord]:
        query = select(ListingEntryRecord).where(ListingEntryRecord.trip_id == trip_id)
        if not include_removed:
            query = query.where(ListingEntryRecord.position.is_not(None))
        return list(self.session.scalars(query.order_by(ListingEntryRecord.position)))

    def entry(self, trip_id: UUID, entry_id: UUID) -> ListingEntryRecord | None:
        entry = self.session.get(ListingEntryRecord, entry_id)
        if entry is None or entry.trip_id != trip_id or entry.position is None:
            return None
        return entry

    def replace_entries(self, trip_id: UUID, urls: list[ListingURL]) -> None:
        by_room = {entry.room_id: entry for entry in self.entries(trip_id, include_removed=True)}
        for position, url in enumerate(urls):
            entry = by_room.pop(url.room_id, None)
            if entry is None:
                self.session.add(ListingEntryRecord(
                    trip_id=trip_id, room_id=url.room_id, original_url=url.original_url,
                    canonical_url=url.canonical_url, position=position,
                ))
            else:
                entry.original_url = url.original_url
                entry.position = position
        for entry in by_room.values():
            entry.position = None

    def latest_input(self, entry_id: UUID) -> ListingInputRecord | None:
        return self.session.scalar(
            select(ListingInputRecord).where(ListingInputRecord.entry_id == entry_id)
            .order_by(ListingInputRecord.revision.desc()).limit(1)
        )

    def save_input(
        self, entry_id: UUID, source: ListingInput, facts: ListingFacts | None = None,
        *, import_attempt_id: UUID | None = None,
    ) -> None:
        self.session.add(ListingInputRecord(
            id=source.input_id, entry_id=entry_id, revision=source.revision, source=source.source,
            text=source.text, sha256=source.sha256, captured_at=source.captured_at.isoformat(),
            imported_facts=facts.model_dump(mode="json", exclude_defaults=True) if facts is not None else None,
        ))
        if import_attempt_id is not None:
            self.session.flush()
            self.session.add(ImportedInputRecord(input_id=source.input_id, attempt_id=import_attempt_id))

    def input_import_attempt(self, source: ListingInputRecord) -> ImportAttemptRecord | None:
        if source.source != "apify_import":
            return None
        origin = self.session.get(ImportedInputRecord, source.id)
        if origin is not None:
            return self.session.get(ImportAttemptRecord, origin.attempt_id)
        # Existing P04 data predates the explicit link. Each successful attempt
        # appended exactly one input at its saved dependency revision plus one.
        return self.session.scalar(
            select(ImportAttemptRecord).where(
                ImportAttemptRecord.entry_id == source.entry_id,
                ImportAttemptRecord.state == "succeeded",
                func.coalesce(ImportAttemptRecord.input_revision, 0) + 1 == source.revision,
            )
        )

    def has_unresolved_run(self, entry_id: UUID) -> bool:
        return self.session.scalar(
            select(ImportAttemptRecord.id).where(
                ImportAttemptRecord.entry_id == entry_id, ImportAttemptRecord.run_id.is_not(None),
            ).limit(1)
        ) is not None

    def latest_attempt(self, entry_id: UUID) -> ImportAttemptRecord | None:
        return self.session.scalar(
            select(ImportAttemptRecord).where(ImportAttemptRecord.entry_id == entry_id)
            .order_by(ImportAttemptRecord.started_at.desc(), ImportAttemptRecord.id.desc()).limit(1)
        )

    def trip_attempts(self, trip_id: UUID) -> list[ImportAttemptRecord]:
        return list(self.session.scalars(
            select(ImportAttemptRecord)
            .join(ListingEntryRecord, ListingEntryRecord.id == ImportAttemptRecord.entry_id)
            .where(ListingEntryRecord.trip_id == trip_id)
        ))
