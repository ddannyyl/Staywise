from datetime import date
from decimal import Decimal

import pytest

from app.domain.constraints import compare_listing
from app.schemas.listing import AmenityObservation, ListingSnapshot, Quote
from app.schemas.trip import TripCreate


def make_trip(**overrides) -> TripCreate:
    values = {
        "check_in": date(2027, 5, 1),
        "check_out": date(2027, 5, 4),
        "guests": 2,
        "budget_total": Decimal("500.00"),
        "currency": "CAD",
        "requires_pet_friendly": False,
    }
    values.update(overrides)
    return TripCreate(**values)


def matching_quote(**overrides) -> Quote:
    values = {
        "check_in": date(2027, 5, 1),
        "check_out": date(2027, 5, 4),
        "guests": 2,
        "total": Decimal("450.00"),
        "currency": "CAD",
    }
    values.update(overrides)
    return Quote(**values)


def check(result, code):
    return next(item for item in result.checks if item.code == code)


def test_fully_matching_listing_is_eligible_and_quote_is_comparable():
    trip = make_trip(
        required_amenities=["Wi-Fi"],
        minimum_separate_beds=2,
        minimum_private_bedrooms=1,
    )
    listing = ListingSnapshot(
        max_guests=4,
        quote=matching_quote(),
        separate_beds=2,
        bedrooms=1,
        amenities={"wi-fi": AmenityObservation(state="present", evidence_excerpt="Wi-Fi included")},
    )

    result = compare_listing(1, trip, listing)

    assert result.status == "eligible"
    assert result.comparable_total == Decimal("450.00")
    assert result.relative_price is None
    assert result.verification_questions == []
    assert check(result, "amenity:wi-fi").status == "pass"


@pytest.mark.parametrize(
    ("quote_changes", "expected_fragment"),
    [
        ({"check_in": date(2027, 5, 2)}, "check-in date does not match"),
        ({"check_out": None}, "check-out date is missing"),
        ({"guests": 1}, "guest count does not match"),
        ({"currency": "USD"}, "currency does not match"),
        ({"total": None}, "quote total is missing"),
    ],
)
def test_mismatched_or_incomplete_quote_blocks_price_comparison(quote_changes, expected_fragment):
    result = compare_listing(
        1, make_trip(), ListingSnapshot(max_guests=5, quote=matching_quote(**quote_changes))
    )

    assert result.status == "needs_verification"
    assert result.comparable_total is None
    assert check(result, "quote_comparability").status == "unknown"
    assert expected_fragment in check(result, "quote_comparability").message
    assert result.verification_questions


def test_capacity_failure_is_not_offset_by_unknown_quote():
    result = compare_listing(
        1, make_trip(), ListingSnapshot(max_guests=1, quote=None)
    )

    assert result.status == "ineligible"
    assert check(result, "capacity").status == "fail"
    assert check(result, "quote_comparability").status == "unknown"


def test_unknown_capacity_and_sleeping_counts_need_verification():
    result = compare_listing(
        1,
        make_trip(minimum_separate_beds=2, minimum_private_bedrooms=1),
        ListingSnapshot(quote=matching_quote()),
    )

    assert result.status == "needs_verification"
    assert check(result, "capacity").status == "unknown"
    assert check(result, "separate_beds").status == "unknown"
    assert check(result, "bedrooms").status == "unknown"
    assert len(result.verification_questions) == 3


@pytest.mark.parametrize(
    ("total", "expected_status"),
    [(Decimal("500.00"), "pass"), (Decimal("500.01"), "fail")],
)
def test_budget_boundary(total, expected_status):
    result = compare_listing(1, make_trip(), ListingSnapshot(quote=matching_quote(total=total)))

    assert check(result, "budget").status == expected_status
    assert result.status == ("ineligible" if expected_status == "fail" else "needs_verification")


def test_budget_is_not_evaluated_against_incomparable_quote():
    result = compare_listing(
        1, make_trip(), ListingSnapshot(quote=matching_quote(guests=1))
    )

    assert check(result, "budget").status == "unknown"
    assert result.comparable_total is None


@pytest.mark.parametrize(
    ("observation", "expected_status"),
    [
        (None, "unknown"),
        (AmenityObservation(state="unknown"), "unknown"),
        (AmenityObservation(state="conditional", conditions="summer only"), "unknown"),
        (AmenityObservation(state="absent", evidence_excerpt="No parking"), "fail"),
        (AmenityObservation(state="present"), "pass"),
    ],
)
def test_required_amenity_states_are_preserved(observation, expected_status):
    result = compare_listing(
        1,
        make_trip(required_amenities=["Parking"]),
        ListingSnapshot(
            max_guests=2,
            quote=matching_quote(),
            amenities={} if observation is None else {"PARKING": observation},
        ),
    )

    assert check(result, "amenity:parking").status == expected_status
    if expected_status == "unknown":
        assert result.status == "needs_verification"
        assert result.verification_questions


def test_sleeping_shortfall_and_absent_amenity_make_listing_ineligible():
    result = compare_listing(
        1,
        make_trip(required_amenities=["Parking"], minimum_separate_beds=2),
        ListingSnapshot(
            max_guests=2,
            quote=matching_quote(),
            separate_beds=1,
            amenities={"Parking": AmenityObservation(state="absent")},
            sleeping_spaces=["sofa bed", "bed"],
        ),
    )

    assert result.status == "ineligible"
    assert check(result, "separate_beds").status == "fail"
    assert check(result, "amenity:parking").status == "fail"


def test_missing_trip_currency_prevents_quote_comparison():
    result = compare_listing(
        1,
        make_trip(currency=None, budget_total=None),
        ListingSnapshot(max_guests=2, quote=matching_quote()),
    )

    assert result.status == "needs_verification"
    assert result.comparable_total is None
    assert "trip currency is not set" in check(result, "quote_comparability").message


@pytest.mark.parametrize(
    ("pet_state", "expected_check", "expected_listing_status"),
    [
        ("present", "pass", "eligible"),
        ("absent", "fail", "ineligible"),
        ("conditional", "unknown", "needs_verification"),
        ("unknown", "unknown", "needs_verification"),
    ],
)
def test_required_pet_friendly_policy(pet_state, expected_check, expected_listing_status):
    trip = make_trip(requires_pet_friendly=True)
    listing = ListingSnapshot(
        max_guests=2,
        quote=matching_quote(),
        pets_allowed=AmenityObservation(
            state=pet_state,
            conditions="subject to host approval" if pet_state == "conditional" else None,
            evidence_excerpt="Pets allowed" if pet_state == "present" else None,
        ),
    )

    result = compare_listing(1, trip, listing)

    assert check(result, "pet_friendly").status == expected_check
    assert result.status == expected_listing_status
    if expected_check == "unknown":
        assert "pet" in result.verification_questions[0].lower()


def test_pet_policy_is_not_a_constraint_when_trip_does_not_require_pet_friendly_stay():
    result = compare_listing(
        1,
        make_trip(requires_pet_friendly=False),
        ListingSnapshot(max_guests=2, quote=matching_quote()),
    )

    assert result.status == "eligible"
    assert not any(item.code == "pet_friendly" for item in result.checks)
