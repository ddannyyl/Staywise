"""M1 acceptance flow using the real FastAPI, persistence and rule services."""

import http.client
import socket

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.p09_acceptance_support import FakeApifyTransport, FakeGeminiTransport, make_app, run_m1_demo
from tests.p09_fixture_projection import project_expected_facts, project_expected_payload, unmapped_fixture_fact_paths


@pytest.fixture(autouse=True)
def forbid_live_network(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("P09 uses fake provider transports; outbound network is forbidden")

    monkeypatch.setattr(http.client, "HTTPSConnection", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def test_three_listing_acceptance_recovery_restart_and_requirement_recompute(tmp_path):
    db_path = tmp_path / "p09-m1.db"
    apify = FakeApifyTransport()
    gemini = FakeGeminiTransport()
    with TestClient(make_app(db_path, apify, gemini)) as client:
        result = run_m1_demo(client, apify, gemini)

    # Simulate application restart, then ensure persisted inputs, reviews,
    # preference selection and deterministic results remain available.
    with TestClient(create_app(db_path)) as reopened:
        trip_path = f"/api/v1/trips/{result['trip_id']}"
        trip = reopened.get(trip_path)
        assert trip.status_code == 200
        assert len(trip.json()["entries"]) == 3
        assert all(row["review_state"] == "complete" for row in trip.json()["entries"])
        preferences = reopened.get(trip_path + "/preferences")
        assert preferences.status_code == 200
        assert preferences.json()["valued_amenities"] == ["wifi"]
        comparison = reopened.post(trip_path + "/compare")
        assert comparison.status_code == 200
        assert len(comparison.json()["listings"]) == 3
        assert all(row["overall"] is None for row in comparison.json()["listings"])

    assert result["live_provider_calls"] == 0
    assert result["fake_gemini_calls"] == 2  # one malformed attempt, one explicit retry
    assert result["fake_apify_calls"] >= 7


def test_p03_expected_labels_project_only_supported_runtime_fields():
    from tests.p09_acceptance_support import FIXTURES

    for name in ("m1-cedar-courtyard", "m1-maple-loft", "m1-willow-garden"):
        path = FIXTURES / f"{name}.expected.json"
        facts = project_expected_facts(path)
        payload = project_expected_payload(path)
        assert facts.title.state == "known"
        assert facts.quote.total.state in {"known", "unknown"}
        assert facts.quote.currency.state in {"known", "unknown"}
        assert set(payload) == {
            "title", "max_humans", "bedrooms", "beds", "quote", "pets", "amenity_completeness",
            "amenities", "cancellation", "location_label",
        }
        # These fields exist in the label envelope but are not direct runtime DTO fields.
        assert "kind" not in payload["quote"] and "fees" not in payload["quote"]
        assert "fee_basis" not in payload["pets"]
        assert "sleeping_spaces" not in payload and "coordinates" not in payload
        unmapped = unmapped_fixture_fact_paths(path)
        assert {"quote.kind", "quote.fees", "pets.fee_basis", "sleeping_spaces"} <= unmapped
        assert {"location.coordinates", "location.precision", "cancellation.free_before_date"} <= unmapped
        if name in {"m1-cedar-courtyard", "m1-willow-garden"}:
            assert "amenities.wifi" in unmapped  # Label alias is not a lexical runtime ID.
        else:
            assert "amenities.wifi" not in unmapped  # Maple's source explicitly says “Wi-Fi”.

    willow = project_expected_facts(FIXTURES / "m1-willow-garden.expected.json")
    willow_payload = project_expected_payload(FIXTURES / "m1-willow-garden.expected.json")
    assert willow.quote.guests.value == 2
    assert willow.quote.pets.value == 0
    assert willow.quote.fee_completeness.value == "unknown"
    assert willow.amenities["free-parking"].state == "conditional"
    assert "wireless-internet" in willow.amenities and "wifi" not in willow.amenities
    assert "washer" not in willow_payload["amenities"]  # Fixture correction needs explicit API action.
    assert "amenities.washer" in unmapped_fixture_fact_paths(FIXTURES / "m1-willow-garden.expected.json")
    assert willow.coordinates.value is None
