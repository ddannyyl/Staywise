"""Latest locally retained route estimate for each listing entry."""

from uuid import UUID

from sqlalchemy import ForeignKey, JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.models.shortlist import Base


class RouteEstimateRecord(Base):
    __tablename__ = "route_estimates"

    entry_id: Mapped[UUID] = mapped_column(
        ForeignKey("listing_entries.id", ondelete="CASCADE"), primary_key=True,
    )
    estimate: Mapped[dict] = mapped_column(JSON)
