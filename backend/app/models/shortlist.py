"""SQLite records for the trip, its entries, and immutable source inputs."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, ForeignKey, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.schemas.listing import ListingFacts, ListingInput


class Base(DeclarativeBase):
    pass


class TripRecord(Base):
    __tablename__ = "trips"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    revision: Mapped[int] = mapped_column(default=1)
    requirements: Mapped[dict] = mapped_column(JSON)


class ListingEntryRecord(Base):
    __tablename__ = "listing_entries"
    __table_args__ = (UniqueConstraint("trip_id", "room_id"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    trip_id: Mapped[UUID] = mapped_column(ForeignKey("trips.id", ondelete="CASCADE"))
    room_id: Mapped[str]
    original_url: Mapped[str] = mapped_column(Text)
    canonical_url: Mapped[str] = mapped_column(Text)
    position: Mapped[int | None]


class ListingInputRecord(Base):
    __tablename__ = "listing_inputs"
    __table_args__ = (UniqueConstraint("entry_id", "revision"),)

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    entry_id: Mapped[UUID] = mapped_column(ForeignKey("listing_entries.id", ondelete="CASCADE"))
    revision: Mapped[int]
    source: Mapped[str]
    text: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str]
    captured_at: Mapped[str]
    imported_facts: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))

    def source_input(self) -> ListingInput:
        return ListingInput(
            input_id=self.id, revision=self.revision, source=self.source, text=self.text,
            sha256=self.sha256, captured_at=datetime.fromisoformat(self.captured_at),
        )

    def fact_candidates(self) -> ListingFacts | None:
        return ListingFacts.model_validate(self.imported_facts) if self.imported_facts is not None else None


class ImportAttemptRecord(Base):
    __tablename__ = "import_attempts"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    entry_id: Mapped[UUID] = mapped_column(ForeignKey("listing_entries.id", ondelete="CASCADE"), index=True)
    input_revision: Mapped[int | None]
    request_context: Mapped[dict] = mapped_column(JSON)
    started_at: Mapped[str]
    finished_at: Mapped[str | None]
    state: Mapped[str]
    failure_code: Mapped[str | None]
    run_id: Mapped[str | None]
    build_id: Mapped[str | None]
    remote_cleanup_state: Mapped[str] = mapped_column(default="not_applicable")


class ImportedInputRecord(Base):
    __tablename__ = "imported_input_origins"

    input_id: Mapped[UUID] = mapped_column(ForeignKey("listing_inputs.id", ondelete="CASCADE"), primary_key=True)
    attempt_id: Mapped[UUID] = mapped_column(ForeignKey("import_attempts.id", ondelete="CASCADE"), unique=True)
