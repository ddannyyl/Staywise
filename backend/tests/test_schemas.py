from datetime import datetime
from decimal import Decimal
from hashlib import sha256

import pytest
from pydantic import ValidationError

from app.schemas.listing import (
    AmenityObservation, ExtractionDraft, Fact, ListingFacts, ListingInput, ListingSnapshot, Provenance,
)
from app.schemas.shortlist import ListingURL, ShortlistReplace
from app.schemas.trip import Coordinates, TripCreate
from tests.helpers import INPUT_ID, NOW, known, listing, quote, route, trip


@pytest.mark.parametrize("count", [2, 10])
def test_shortlist_boundary_counts_and_original_links(count):
    urls = [f"https://www.airbnb.ca/rooms/{index + 1}?check_in=2027-03-10#photos" for index in range(count)]
    assert ShortlistReplace(expected_revision=1, urls=urls).urls == urls
    entry = ListingURL(original_url=urls[0])
    assert entry.original_url == urls[0]
    assert entry.room_id == "1"
    assert entry.canonical_url == "https://www.airbnb.com/rooms/1"


@pytest.mark.parametrize("count", [0, 1, 11])
def test_shortlist_rejects_outside_boundary(count):
    with pytest.raises(ValidationError):
        ShortlistReplace(expected_revision=1, urls=[f"https://airbnb.ca/rooms/{i+1}" for i in range(count)])


def test_shortlist_deduplicates_benign_cross_host_variations_with_indexes():
    with pytest.raises(ValidationError, match="conflicting indexes 0 and 1"):
        ShortlistReplace(expected_revision=1, urls=[
            "https://airbnb.ca/rooms/123/?guests=4", "https://www.airbnb.com/rooms/123#photos",
        ])


@pytest.mark.parametrize("url", [
    "http://airbnb.ca/rooms/1", "https://evil.example/rooms/1", "https://airbnb.ca.evil.example/rooms/1",
    "https://airbnb.ca@evil.example/rooms/1", "https://evil@airbnb.ca/rooms/1",
    "https://user:password@airbnb.ca/rooms/1", "https://airbnb.ca:443/rooms/1",
    "https://airbnb.ca:/rooms/1", "https://airbnb.ca/rooms/1/more", "https://airbnb.ca/s/short",
    "https://airbnb.ca/rooms/0", "https://airbnb.ca/rooms/a", "https://airbnb.ca/rooms/%31",
    "https://airbnb.ca/rooms/1\n", " https://airbnb.ca/rooms/1", "https://airbnb.ca\\evil/rooms/1",
    "https://airbnb.co.uk/rooms/1", "https://airbnb.ca/rooms/1?" + "x" * 2048,
])
def test_untrusted_unsupported_or_oversized_urls_rejected(url):
    with pytest.raises(ValidationError):
        ListingURL(original_url=url)


@pytest.mark.parametrize("overrides", [
    {"guests": 0}, {"guests": True}, {"guests": 2.0}, {"guests": "4"}, {"guests": 2147483648},
    {"pets": -1}, {"pets": False}, {"min_beds": -1}, {"min_bedrooms": 2147483648},
    {"check_out": "2027-03-10"}, {"check_out": "2027-03-09"},
    {"total_budget": "0"}, {"total_budget": "-1"}, {"total_budget": "NaN"},
    {"total_budget": "Infinity"}, {"total_budget": "1.001"}, {"total_budget": 1000.01},
    {"total_budget": "1234567890123456789"}, {"currency": "ZZZ"}, {"currency": "CÄD"},
    {"currency": None}, {"target_driving_minutes": 0}, {"target_driving_minutes": "NaN"},
    {"target_driving_minutes": "Infinity"}, {"optional_preferences_text": "a" * 4001},
    {"valued_amenities": ["wifi", "wifi"]}, {"valued_amenities": ["Wi-Fi"]},
    {"required_amenities": ["wifi"]}, {"requires_pet_friendly": True},
    {"target_destination": {"label": " "}}, {"target_destination": {"label": "x" * 501}},
])
def test_invalid_requirements_rejected(overrides):
    with pytest.raises(ValidationError):
        trip(**overrides)


def test_requirement_defaults_and_no_invented_stay_length_limit():
    result = trip(check_out="2030-03-10", currency=" cad ")
    assert result.guests == 4  # Actor requests must map this entire count to adults.
    assert result.pets == result.min_beds == result.min_bedrooms == 0
    assert result.currency == "CAD"
    assert result.target_driving_minutes is result.target_destination is None
    assert result.total_budget == Decimal("1000.00")


@pytest.mark.parametrize(("currency", "valid", "invalid"), [
    ("JPY", "1000", "1000.1"), ("CAD", "1000.01", "1000.001"),
    ("KWD", "1000.001", "1000.0001"), ("CLF", "1000.0001", "1000.00001"),
])
def test_currency_money_scale_on_requirements_and_quotes(currency, valid, invalid):
    assert trip(currency=currency, total_budget=valid).total_budget == Decimal(valid)
    assert quote(currency=known(currency), total=known(valid)).total.value == Decimal(valid)
    with pytest.raises(ValidationError):
        trip(currency=currency, total_budget=invalid)
    with pytest.raises(ValidationError):
        quote(currency=known(currency), total=known(invalid))


def test_known_zero_quote_is_distinct_from_missing_and_roundtrips_as_decimal_string():
    result = quote(total=known("0.00"))
    assert result.total.value == 0
    assert quote(total={}).total.value is None
    assert '"value":"0.00"' in result.model_dump_json()
    assert TripCreate.model_validate_json(trip().model_dump_json()) == trip()


@pytest.mark.parametrize("values", [
    {"state": "known", "value": None}, {"state": "unknown", "value": 4},
    {"state": "conflicting", "value": 4}, {"state": "conditional", "conditions": " "},
    {"state": "known", "value": 4, "conditions": "host approval"},
])
def test_fact_state_consistency(values):
    with pytest.raises(ValidationError):
        Fact[int](**values)


def test_user_edit_provenance_required_and_unknown_defaults_are_null():
    with pytest.raises(ValidationError):
        Fact[int](value=4, state="known", source="user_edit")
    result = Fact[int](**known(4))
    assert result.supported and result.usable
    assert result.evidence_text is None
    assert result.edited_at == NOW
    assert ListingSnapshot().max_humans.value is None


def test_literal_evidence_needs_input_and_apify_support_needs_pointer():
    with pytest.raises(ValidationError):
        Provenance(evidence_text="Sleeps four")
    data = dict(source="apify_import", input_id=INPUT_ID, evidence_text="4", support_validated=True)
    assert not Provenance(**data).supported
    assert Provenance(**data, json_pointer="/capacity").supported


@pytest.mark.parametrize("value", ["", "x" * 2001])
def test_evidence_bounds(value):
    with pytest.raises(ValidationError):
        Provenance(input_id=INPUT_ID, evidence_text=value)


def test_conditional_amenities_need_conditions_and_bound_lists_cannot_truncate():
    with pytest.raises(ValidationError):
        AmenityObservation(state="conditional")
    with pytest.raises(ValidationError):
        ListingSnapshot(amenities={f"concept_{i}": {} for i in range(501)})


@pytest.mark.parametrize("overrides", [
    {"latitude": "90.01"}, {"latitude": "-90.01"}, {"longitude": "180.01"},
    {"longitude": "-180.01"}, {"latitude": "NaN"}, {"longitude": "Infinity"},
])
def test_coordinate_bounds_and_finite_values(overrides):
    with pytest.raises(ValidationError):
        Coordinates(**(dict(latitude=0, longitude=0, precision="exact") | overrides))


@pytest.mark.parametrize("overrides", [
    {"minutes": "-1"}, {"km": "NaN"}, {"minutes": "Infinity"},
    {"retrieved_at": datetime(2026, 11, 20)}, {"provider": None}, {"origin": None},
    {"profile": "walking"}, {"traffic_adjusted": True}, {"is_estimate": False},
])
def test_invalid_route_metadata_rejected(overrides):
    with pytest.raises(ValidationError):
        route(**overrides)


def test_raw_input_draft_snapshot_are_distinct_and_json_roundtrip():
    text = "Synthetic raw input"
    raw = ListingInput(input_id=INPUT_ID, revision=1, source="fixture", text=text,
                       sha256=sha256(text.encode()).hexdigest(), captured_at=NOW)
    saved = listing()
    draft = ExtractionDraft(input_id=INPUT_ID, input_revision=1, model_version="fake-test",
                            prompt_version="v1", facts=saved.model_dump(include=set(ListingFacts.model_fields)))
    assert not hasattr(draft, "review_state")
    assert raw.text == text
    assert ListingSnapshot.model_validate_json(saved.model_dump_json()) == saved
    with pytest.raises(ValidationError, match="frozen"):
        raw.text = "overwrite immutable input"
    with pytest.raises(ValidationError):
        ListingSnapshot.model_validate(draft.model_dump())


@pytest.mark.parametrize("text", ["", "x" * 100001])
def test_pasted_text_bounds(text):
    with pytest.raises(ValidationError):
        ListingInput(input_id=INPUT_ID, revision=1, source="pasted_text", text=text,
                     sha256="a" * 64, captured_at=NOW)


def test_significant_digits_are_checked_without_decimal_context_rounding():
    with pytest.raises(ValidationError, match="18 significant"):
        trip(total_budget="1.000000000000000000000000000001")
    assert trip(total_budget="1e1000").total_budget == Decimal("1e1000")
    assert trip(total_budget="1000.000000000000000000000000000000").total_budget == 1000


@pytest.mark.parametrize("currency", ["BGN", "ANG", "BTC"])
def test_withdrawn_or_non_iso_currency_codes_are_rejected(currency):
    with pytest.raises(ValidationError):
        trip(currency=currency)


def test_new_code_and_iso_no_minor_unit_do_not_assume_two_decimal_scale():
    assert trip(currency="XAD", total_budget="1000.01").currency == "XAD"
    assert trip(currency="XAU", total_budget="0.001").total_budget == Decimal("0.001")
