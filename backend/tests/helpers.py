"""Synthetic reviewed assertions for focused tests; no extraction is simulated."""

from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from app.schemas.listing import ListingSnapshot, Quote, RouteEstimate
from app.schemas.trip import Coordinates, TripCreate

NOW = datetime(2026, 11, 20, tzinfo=timezone.utc)
INPUT_ID = UUID("20000000-0000-4000-8000-000000000001")
ORIGIN = Coordinates(latitude="43.4", longitude="-80.5", precision="exact")
DESTINATION = Coordinates(latitude="43.5", longitude="-80.6", precision="exact")


def known(value, **overrides):
    return dict(value=value, state="known", source="user_edit", edited_at=NOW,
                prior_snapshot_revision=0) | overrides


def observed(state="present", **overrides):
    return dict(source="user_edit", edited_at=NOW, prior_snapshot_revision=0, state=state) | overrides


def trip(**overrides):
    return TripCreate(**(dict(check_in=date(2027, 3, 10), check_out=date(2027, 3, 14),
                             guests=4, total_budget="1000.00", currency="CAD") | overrides))


def quote(**overrides):
    return Quote(**(dict(
        check_in=known(date(2027, 3, 10)), check_out=known(date(2027, 3, 14)),
        guests=known(4), pets=known(0), total=known(Decimal("1000.00")), currency=known("CAD"),
        fee_completeness=known("complete"), pet_fee_applicability=known("not_applicable"),
    ) | overrides))


def listing(**overrides):
    return ListingSnapshot(**(dict(
        input_id=INPUT_ID, input_revision=1, reviewed_input_revision=1,
        review_state="complete", max_humans=known(4), beds=known(3), bedrooms=known(2),
        quote=quote(), coordinates=known(ORIGIN),
    ) | overrides))


def driving_trip(**overrides):
    return trip(**(dict(target_driving_minutes="60", target_destination={
        "label": "Synthetic destination", "coordinates": DESTINATION, "confirmed_by_user": True,
    }) | overrides))


def route(**overrides):
    return RouteEstimate(**(dict(state="available", minutes="60", km="30", origin=ORIGIN,
        destination=DESTINATION, provider="offline_test", retrieved_at=NOW) | overrides))


def changed(model, **overrides):
    """Revalidate edits rather than bypassing validation with model_copy."""
    return type(model).model_validate(model.model_dump() | overrides)
