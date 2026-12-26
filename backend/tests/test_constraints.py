from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.domain.constraints import compare_listing, compare_listings
from app.schemas.listing import ListingSnapshot, PetPolicy
from tests.helpers import (
    DESTINATION, INPUT_ID, changed, driving_trip, known, listing, observed,
    quote, route, trip,
)


def codes(result):
    return {reason.code for reason in result.reasons}


def test_m1_components_remain_visible_without_overall():
    result = compare_listing(1, trip(), listing())
    assert result.eligibility == "eligible"
    assert result.price_comparable
    assert result.comparable_total == Decimal("1000.00")
    assert result.components["price"].value == 50
    assert result.components["driving"].status == "unknown"
    assert "amenities" not in result.components
    assert result.overall is result.recommendation is None
    assert "ROUTE_UNAVAILABLE" not in codes(result)
    assert not any("driving estimate" in question for question in result.verification_questions)


@pytest.mark.parametrize("total", ["1000.00", "1000.01", "5000.00"])
def test_price_target_is_soft_and_actual_total_is_unchanged(total):
    result = compare_listing(1, trip(), listing(quote=quote(total=known(total))))
    assert result.eligibility == "eligible"
    assert result.comparable_total == Decimal(total)
    assert result.quoted_total.amount == Decimal(total)
    assert not any(item.severity == "failure" for item in result.reasons)


@pytest.mark.parametrize(("field", "value", "code"), [
    ("check_in", date(2027, 3, 9), "QUOTE_CHECK_IN_MISMATCH"),
    ("check_out", date(2027, 3, 15), "QUOTE_CHECK_OUT_MISMATCH"),
    ("guests", 5, "QUOTE_HUMANS_MISMATCH"),
    ("currency", "USD", "QUOTE_CURRENCY_MISMATCH"),
    ("pets", 1, "QUOTE_PETS_MISMATCH"),
    ("fee_completeness", "incomplete", "QUOTE_FEE_COMPLETENESS_UNRESOLVED"),
    ("pet_fee_applicability", "unknown", "QUOTE_PET_FEE_APPLICABILITY_UNRESOLVED"),
])
def test_quote_mismatch_keeps_captured_price(field, value, code):
    result = compare_listing(1, trip(), listing(quote=quote(**{field: known(value)})))
    assert result.eligibility == "needs_verification"
    assert code in codes(result)
    assert result.quoted_total.amount == 1000
    assert result.quoted_total.fact_status == "supported"
    assert result.comparable_total is None
    assert result.components["price"].value is None
    assert result.verification_questions


@pytest.mark.parametrize("field", [
    "check_in", "check_out", "guests", "pets", "total", "currency",
    "fee_completeness", "pet_fee_applicability",
])
def test_each_missing_quote_fact_is_unknown(field):
    result = compare_listing(1, trip(), listing(quote=quote(**{field: {}})))
    assert result.eligibility == "needs_verification"
    assert not result.price_comparable


def test_nightly_price_and_occupancy_never_fill_quote_context():
    result = compare_listing(1, trip(), listing(
        max_humans=known(20), quote=quote(total={}, guests={}, nightly_rate=known("100")),
    ))
    assert result.comparable_total is None
    assert {"QUOTE_TOTAL_UNKNOWN", "QUOTE_HUMANS_UNKNOWN"} <= codes(result)


@pytest.mark.parametrize(("field", "value", "requirement", "code"), [
    ("max_humans", 3, {}, "HUMAN_CAPACITY_BELOW_REQUIRED"),
    ("beds", 2, {"min_beds": 3}, "BEDS_BELOW_REQUIRED"),
    ("bedrooms", 0, {"min_bedrooms": 1}, "BEDROOMS_BELOW_REQUIRED"),
])
def test_failure_beats_unknown_quote_and_benefits(field, value, requirement, code):
    result = compare_listing(1, trip(valued_amenities=["wifi"], **requirement), listing(**{
        field: known(value), "amenities": {"wifi": observed()}, "quote": quote(total={}),
    }))
    assert result.eligibility == "ineligible"
    assert {code, "QUOTE_TOTAL_UNKNOWN"} <= codes(result)
    assert result.components["amenities"].value == 100
    failure = next(reason for reason in result.reasons if reason.code == code)
    assert failure.provenance.source == "user_edit"
    assert failure.provenance.prior_snapshot_revision == 0


@pytest.mark.parametrize("field", ["max_humans", "beds", "bedrooms"])
def test_missing_required_counts_need_verification(field):
    result = compare_listing(1, trip(min_beds=3, min_bedrooms=2), listing(**{field: {}}))
    assert result.eligibility == "needs_verification"


def test_zero_minima_skip_unknown_counts_and_arrangements_do_not_imply_beds():
    saved = listing(beds={}, bedrooms={}, sleeping_arrangements=[known("sleeps four")])
    assert compare_listing(1, trip(), saved).eligibility == "eligible"
    assert compare_listing(1, trip(min_beds=1), saved).eligibility == "needs_verification"


@pytest.mark.parametrize("overrides", [
    {"review_state": "required"}, {"review_state": "stale"},
    {"input_revision": 2}, {"reviewed_input_revision": None},
])
def test_unreviewed_or_changed_source_never_confirms_even_failure(overrides):
    result = compare_listing(1, trip(), listing(max_humans=known(1), **overrides))
    assert result.eligibility == "needs_verification"
    assert result.components["price"].status == "unknown"
    assert result.quoted_total.fact_status == "unverified"
    assert not any(item.severity == "failure" for item in result.reasons)


@pytest.mark.parametrize("fact", [
    {"state": "known", "value": 4},
    {"state": "known", "value": 4, "source": "pasted_text", "input_id": INPUT_ID,
     "evidence_text": "Sleeps four", "support_validated": False},
    {"state": "conditional", "value": 4, "conditions": "host approval"},
    {"state": "conflicting", "value": None},
    {"state": "known", "value": 4, "source": "fixture", "support_validated": True,
     "input_id": UUID("20000000-0000-4000-8000-000000000002"), "evidence_text": "Sleeps four"},
])
def test_unsupported_or_qualified_counts_stay_unknown(fact):
    result = compare_listing(1, trip(), listing(max_humans=fact))
    assert result.eligibility == "needs_verification"
    assert "MAX_HUMANS_UNKNOWN" in codes(result)


def test_supported_source_retains_original_provenance():
    sourced = dict(state="known", value=4, source="pasted_text", input_id=INPUT_ID,
                   evidence_text="Up to four guests", support_validated=True)
    result = compare_listing(1, trip(), listing(max_humans=sourced))
    assert result.eligibility == "eligible"
    assert next(r for r in result.reasons if r.fact_path == "max_humans").provenance.source == "pasted_text"


@pytest.mark.parametrize(("state", "expected", "unresolved"), [
    ("present", Decimal(100), 0), ("absent", Decimal(0), 0),
    ("unknown", None, 1), ("conflicting", None, 1), ("conditional", None, 1),
])
def test_valued_amenities_affect_score_only(state, expected, unresolved):
    observation = observed(state, **({"conditions": "summer only"} if state == "conditional" else {}))
    result = compare_listing(1, trip(valued_amenities=["parking"]), listing(amenities={"parking": observation}))
    assert result.eligibility == "eligible"
    assert result.components["amenities"].value == expected
    assert result.components["amenities"].unresolved == unresolved


@pytest.mark.parametrize(("completeness", "expected"), [
    (known("complete"), 0), (known("incomplete"), None), ({}, None),
    ({"value": "complete", "state": "known"}, None),
])
def test_omission_is_not_advertised_only_with_supported_complete_list(completeness, expected):
    result = compare_listing(1, trip(valued_amenities=["wifi"]), listing(amenity_completeness=completeness))
    assert result.components["amenities"].value == expected
    assert result.components["amenities"].not_advertised == (["wifi"] if expected == 0 else [])
    assert "AMENITY_ABSENT" not in codes(result)


def test_complete_list_cannot_override_explicit_unknown_or_unsupported_observation():
    result = compare_listing(1, trip(valued_amenities=["wifi"]), listing(
        amenities={"wifi": {"state": "present"}}, amenity_completeness=known("complete"),
    ))
    assert result.components["amenities"].value is None


def test_equal_amenity_weights_and_unselected_unknown_ignored():
    result = compare_listing(1, driving_trip(valued_amenities=["wifi", "parking"]), listing(
        amenities={"wifi": observed(), "parking": observed("absent"), "pool": {}},
    ), route=route())
    assert result.components["amenities"].value == 50
    assert result.overall == Decimal("66.67")
    assert not any("pool" in question for question in result.verification_questions)


def pet_listing(**policy_overrides):
    policy = dict(allowed=known(True), max_count=known(2), restrictions=known("")) | policy_overrides
    return listing(pets=PetPolicy(**policy), quote=quote(pets=known(1), pet_fee_applicability=known("included")))


def test_zero_pets_skip_policy_humans_remain_separate():
    result = compare_listing(1, trip(), listing(pets=PetPolicy(allowed=known(False))))
    assert result.eligibility == "eligible"
    assert not any(reason.fact_path.startswith("pets.") for reason in result.reasons)
    assert compare_listing(1, trip(pets=1), pet_listing()).eligibility == "eligible"


@pytest.mark.parametrize(("policy", "eligibility", "code"), [
    ({"allowed": known(False)}, "ineligible", "PETS_PROHIBITED"),
    ({"max_count": known(0)}, "ineligible", "PET_COUNT_EXCEEDED"),
    ({"allowed": {}}, "needs_verification", "PET_ACCEPTANCE_UNKNOWN"),
    ({"max_count": {"state": "conditional", "value": 2, "conditions": "host approval"}},
     "needs_verification", "PET_COUNT_UNKNOWN"),
    ({"restrictions": {"state": "conditional", "value": "dogs only", "conditions": "host approval"}},
     "needs_verification", "PET_RESTRICTIONS_UNRESOLVED"),
    ({"restrictions": known("dogs under 10 kg")}, "needs_verification", "PET_RESTRICTIONS_UNRESOLVED"),
    ({"allowed": {"state": "conditional", "value": True, "conditions": "host approval"}},
     "needs_verification", "PET_ACCEPTANCE_UNKNOWN"),
])
def test_pet_counts_conditions_and_unknowns(policy, eligibility, code):
    result = compare_listing(1, trip(pets=1), pet_listing(**policy))
    assert result.eligibility == eligibility
    assert code in codes(result)


def test_binary_pet_allowance_needs_no_unstated_count_or_restrictions():
    saved = listing(
        pets=PetPolicy(allowed=known(True)),
        quote=quote(pets=known(1), pet_fee_applicability=known("not_applicable")),
    )
    result = compare_listing(1, trip(pets=1), saved)
    assert result.eligibility == "eligible"
    assert result.price_comparable
    assert not {"PET_COUNT_UNKNOWN", "PET_RESTRICTIONS_UNRESOLVED"} & codes(result)


@pytest.mark.parametrize("fee_state", ["unknown", "excluded"])
def test_positive_pets_need_included_quote_fee_context(fee_state):
    saved = pet_listing()
    saved = changed(saved, quote=changed(saved.quote, pet_fee_applicability=known(fee_state)))
    result = compare_listing(1, trip(pets=1), saved)
    assert result.eligibility == "needs_verification"
    assert not result.price_comparable


def test_positive_pets_with_explicit_no_pet_fee_can_have_comparable_quote():
    saved = pet_listing()
    saved = changed(saved, quote=changed(saved.quote, pet_fee_applicability=known("not_applicable")))
    result = compare_listing(1, trip(pets=1), saved)
    assert result.eligibility == "eligible"
    assert result.price_comparable
    assert result.components["price"].value == 50


def test_included_fee_never_added_twice():
    result = compare_listing(1, trip(pets=1), pet_listing(fee=known("50.00"), fee_currency=known("CAD")))
    assert result.comparable_total == 1000
    assert result.components["price"].value == 50


def test_requirement_edit_recomputes_without_mutating_snapshot():
    saved = listing()
    before = saved.model_dump_json()
    result = compare_listing(1, trip(guests=5), saved)
    assert result.eligibility == "ineligible"
    assert {"QUOTE_HUMANS_MISMATCH", "HUMAN_CAPACITY_BELOW_REQUIRED"} <= codes(result)
    assert saved.model_dump_json() == before
    assert compare_listing(1, trip(), saved).price_comparable


def test_unknown_amenity_hides_overall_keeps_other_components():
    result = compare_listing(1, driving_trip(valued_amenities=["wifi"]), listing(), route=route())
    assert result.components["price"].value == 50
    assert result.components["driving"].value == 100
    assert result.overall is None


@pytest.mark.parametrize("overrides", [
    {"state": "unavailable"}, {"state": "stale"},
    {"origin": changed(DESTINATION, latitude="1")},
    {"destination": changed(DESTINATION, longitude="1")},
    {"origin": changed(route().origin, precision="unknown")},
])
def test_stale_unavailable_mismatched_routes_stay_unknown(overrides):
    result = compare_listing(1, driving_trip(), listing(), route=route(**overrides))
    assert result.eligibility == "eligible"
    assert result.components["driving"].value is None
    assert result.overall is None


@pytest.mark.parametrize("overrides", [
    {"target_destination": None}, {"target_driving_minutes": None},
    {"target_destination": {"label": "unconfirmed", "coordinates": DESTINATION}},
])
def test_unconfigured_travel_never_becomes_zero_minutes(overrides):
    result = compare_listing(1, driving_trip(**overrides), listing(), route=route())
    assert result.components["driving"].status == "unknown"
    assert result.overall is None
    if result.route is not None and result.route.state == "not_requested":
        assert "ROUTE_UNAVAILABLE" not in codes(result)


@pytest.mark.parametrize("precision", ["approximate", "unknown"])
def test_estimates_using_imprecise_coordinates_are_scored_and_precision_preserved(precision):
    origin = changed(route().origin, precision=precision)
    destination = changed(route().destination, precision=precision)
    saved_route = route(origin=origin, destination=destination)
    result = compare_listing(
        1, driving_trip(target_destination={
            "label": "user-confirmed", "coordinates": destination, "confirmed_by_user": True,
        }),
        listing(coordinates=known(origin)), route=saved_route,
    )
    assert result.route.origin.precision == precision
    assert result.route.destination.precision == precision
    assert result.route.minutes == 60
    assert result.components["driving"].value == 100
    assert result.overall is not None


def test_no_selected_amenities_splits_weights_evenly():
    result = compare_listing(1, driving_trip(), listing(), route=route())
    assert set(result.components) == {"price", "driving"}
    assert all(c.weight == Decimal("0.5") for c in result.components.values())
    assert result.overall == Decimal("75.00")


def test_selected_amenities_uses_thirds_cancellation_unscored():
    result = compare_listing(1, driving_trip(valued_amenities=["wifi"]), listing(
        amenities={"wifi": observed()}, cancellation=known("See cancellation terms"),
    ), route=route())
    assert set(result.components) == {"price", "driving", "amenities"}
    assert all(c.weight == Decimal(1) / 3 for c in result.components.values())
    assert result.overall == Decimal("83.33")


def test_display_ties_are_co_leaders_without_hidden_price_tiebreak():
    candidates = {1: listing(), 2: listing(quote=quote(total=known("1000.01")))}
    result = compare_listings(1, driving_trip(), candidates, routes={1: route(), 2: route()})
    assert [item.overall for item in result.listings] == [Decimal("75.00"), Decimal("75.00")]
    assert set(result.leader_ids) == {1, 2}
    assert all(item.recommendation == "co_leader" for item in result.listings)


def test_no_forced_winner_with_ineligible_and_uncertain_entries():
    result = compare_listings(1, driving_trip(), {1: listing(max_humans=known(1)), 2: ListingSnapshot()})
    assert len(result.listings) == 2
    assert result.leader_ids == []
    assert all(item.recommendation is None for item in result.listings)


def test_incomplete_eligible_candidate_prevents_unique_recommendation():
    result = compare_listings(1, driving_trip(), {1: listing(), 2: listing()}, routes={1: route()})
    assert result.listings[0].overall == 75
    assert result.leader_ids == []


def test_known_eligible_leader_over_confirmed_failure():
    result = compare_listings(1, driving_trip(), {1: listing(), 2: listing(max_humans=known(1))}, routes={1: route()})
    assert result.leader_ids == [1]
    assert result.listings[0].recommendation == "leader"


def test_order_invariance_absolute_stability_original_links_and_repeatability():
    candidates = {1: listing(), 2: listing(quote=quote(total=known("900")))}
    urls = {1: "https://airbnb.ca/rooms/1?context=original", 2: "https://airbnb.com/rooms/2"}
    routes = {1: route(), 2: route(), 3: route()}
    first = compare_listings(1, driving_trip(), candidates, routes=routes, original_urls=urls)
    reverse = compare_listings(1, driving_trip(), dict(reversed(list(candidates.items()))), routes=routes, original_urls=urls)
    expanded = compare_listings(1, driving_trip(), candidates | {3: listing()}, routes=routes, original_urls=urls)
    by_id = lambda result: {item.listing_id: item.model_dump() for item in result.listings}
    assert by_id(first) == by_id(reverse)
    assert by_id(first) == {key: value for key, value in by_id(expanded).items() if key in candidates}
    assert first.leader_ids == reverse.leader_ids == expanded.leader_ids == [2]
    assert first.listings[0].original_url == urls[1]
    assert first == compare_listings(1, driving_trip(), candidates, routes=routes, original_urls=urls)


@pytest.mark.parametrize("size", [0, 1, 11])
def test_comparison_rejects_outside_two_to_ten(size):
    with pytest.raises(ValueError, match="2 to 10"):
        compare_listings(1, trip(), {index + 1: listing() for index in range(size)})


@pytest.mark.parametrize("size", [2, 10])
def test_comparison_accepts_boundary_counts(size):
    assert len(compare_listings(1, trip(), {index + 1: listing() for index in range(size)}).listings) == size


def test_comparison_response_schema_enforces_unknown_visibility_and_recommendations():
    result = compare_listing(1, trip(), listing())
    with pytest.raises(ValidationError, match="overall must be hidden"):
        changed(result, overall="50.00")
    with pytest.raises(ValidationError, match="complete scores"):
        changed(result, recommendation="leader")


def test_supported_conditions_are_preserved_in_reasons_without_becoming_confirmed():
    result = compare_listing(1, trip(valued_amenities=["pool"]), listing(
        amenities={"pool": observed("conditional", conditions="summer only")},
    ))
    reason = next(reason for reason in result.reasons if reason.fact_path == "amenities.pool")
    assert reason.severity == "unknown"
    assert reason.conditions == "summer only"
    assert result.components["amenities"].value is None


def test_over_target_driving_only_penalizes_score():
    result = compare_listing(1, driving_trip(), listing(), route=route(minutes="180"))
    assert result.eligibility == "eligible"
    assert result.components["driving"].value == 0
    assert result.overall == Decimal("25.00")
