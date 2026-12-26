"""Synthetic P09 API harness. Provider responses are local authored fakes."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.main import create_app
from app.services.apify import ACTOR, ApifyImporter
from app.services.gemini import GeminiExtractor, GeminiResponse

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "data" / "fixtures"
TRIPS = "/api/v1/trips"
ROOMS = [
    "https://www.airbnb.com/rooms/11111111",
    "https://www.airbnb.com/rooms/22222222",
    "https://www.airbnb.com/rooms/33333333",
]
TRIP = {
    "check_in": "2027-03-10", "check_out": "2027-03-14", "guests": 4, "pets": 1,
    "total_budget": "1000.00", "currency": "CAD", "min_bedrooms": 2, "min_beds": 3,
}


class FakeApifyTransport:
    """Minimal Apify API transport fake; no DNS/socket/provider access."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.run_id = "p09fakeRun"
        self.run_path = f"/v2/actor-runs/{self.run_id}"
        self.row: dict = {}
        self.run = {
            "status": "SUCCEEDED", "defaultDatasetId": "p09dataset",
            "defaultKeyValueStoreId": "p09store", "defaultRequestQueueId": "p09queue",
            "storageIds": {
                "datasets": {"default": "p09dataset"},
                "keyValueStores": {"default": "p09store"},
                "requestQueues": {"default": "p09queue"},
            },
        }

    def request(self, method, path, *, query=None, payload=None):
        self.calls.append((method, path))
        if method == "GET" and path == "/v2/users/me":
            return {"data": {"isPaying": False, "plan": {
                "tier": "FREE", "monthlyUsageCreditsUsd": 5, "monthlyBasePriceUsd": 0,
            }}}
        if method == "GET" and path == "/v2/users/me/limits":
            return {"data": {"limits": {"maxMonthlyUsageUsd": 5}, "current": {"monthlyUsageUsd": 0}}}
        if method == "POST" and path == f"/v2/actors/{ACTOR}/runs":
            room_id = path.rsplit("/", 1)[-1]
            room_id = payload["urls"][0].rsplit("/", 1)[-1]
            self.row = {
                "id": room_id, "url": payload["urls"][0], "title": "Cedar Courtyard House",
                "personCapacity": 4, "bedrooms": 2, "beds": 3,
                "amenityList": ["Wi-Fi", "Free driveway parking", "Private sauna"],
                "price": {"total": Decimal("1010.00"), "perNight": Decimal("252.50"),
                          "checkIn": payload["checkIn"], "checkOut": payload["checkOut"]},
            }
            return {"data": {"id": self.run_id, "buildId": "p09fakeBuild", "status": "SUCCEEDED"}}
        if method == "GET" and path == self.run_path + "/dataset/items":
            return [self.row]
        if method == "GET" and path == self.run_path:
            return {"data": self.run}
        if method == "DELETE" and path.startswith(self.run_path):
            return None
        raise AssertionError(f"Unexpected fake Apify call {method} {path}")


class FakeGeminiTransport:
    """First request deliberately fails; second returns a grounded authored draft."""

    def __init__(self):
        self.calls = 0
        self.last_source = ""

    def generate(self, payload: bytes) -> GeminiResponse:
        self.calls += 1
        request = json.loads(payload)
        self.last_source = request["contents"][0]["parts"][0]["text"]
        if self.calls == 1:
            output = "{malformed synthetic provider output"
        else:
            text = self.last_source
            bed_line = "2 bedrooms, 2 beds."
            amenity_line = "Complete advertised amenity list: Wi-Fi; free on-site parking; hot tub; kitchen."
            assert bed_line in text and amenity_line in text
            output = json.dumps({
                "facts": [
                    {"field": "title", "state": "known", "value": "Maple Loft",
                     "evidence_text": "Title: Maple Loft", "conditions": None},
                    {"field": "beds", "state": "known", "value": 2,
                     "evidence_text": bed_line, "conditions": None},
                ],
                "amenities": [
                    {"state": "present", "source_wording": "Wi-Fi", "evidence_text": amenity_line,
                     "conditions": None},
                ],
            })
        body = {"candidates": [{"finishReason": "STOP", "content": {
            "role": "model", "parts": [{"text": output}],
        }}], "modelVersion": "p09-fake-model"}
        return GeminiResponse(200, json.dumps(body).encode("utf-8"))


def make_app(db_path: Path, apify: FakeApifyTransport, gemini: FakeGeminiTransport):
    importer = ApifyImporter(apify, free_import_enabled=True)
    extractor = GeminiExtractor(gemini, free_extraction_enabled=True)
    return create_app(db_path, importer=importer, extractor=extractor)


def known(value):
    return {"state": "known", "value": value}


def quote_edits(total: str, *, guests=4, pets=1, fee_completeness="complete", pet_fee="included"):
    return {
        "quote.check_in": known(TRIP["check_in"]), "quote.check_out": known(TRIP["check_out"]),
        "quote.guests": known(guests), "quote.pets": known(pets), "quote.total": known(total),
        "quote.currency": known("CAD"), "quote.fee_completeness": known(fee_completeness),
        "quote.pet_fee_applicability": known(pet_fee),
    }


def review_payload(revision, input_revision, *, edits, confirm_paths=(), draft_attempt_id=None):
    return {
        "expected_revision": revision, "expected_input_revision": input_revision,
        "draft_attempt_id": draft_attempt_id, "confirm_paths": list(confirm_paths), "edits": edits,
    }


def load_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def run_m1_demo(client, apify: FakeApifyTransport, gemini: FakeGeminiTransport) -> dict:
    """Run the saved-input/review/compare/recompute path and return a compact result."""
    created = client.post(TRIPS, json=TRIP)
    assert created.status_code == 201, created.text
    trip_path = f"{TRIPS}/{created.json()['trip_id']}"
    saved = client.put(f"{trip_path}/shortlist", json={"expected_revision": 1, "urls": ROOMS})
    assert saved.status_code == 200, saved.text
    entries = saved.json()["entries"]
    paths = [f"{trip_path}/listings/{entry['listing_id']}" for entry in entries]

    imported = client.post(paths[0] + "/import", json={"expected_revision": 2})
    assert imported.status_code == 200, imported.text
    assert imported.json()["entry"]["import_state"] == "succeeded"

    for index, fixture in ((1, "m1-maple-loft.txt"), (2, "m1-willow-garden.txt")):
        current = client.get(trip_path).json()
        result = client.post(paths[index] + "/text", json={
            "expected_revision": current["revision"], "text": load_fixture(fixture),
        })
        assert result.status_code == 201, result.text

    # The first fake Gemini attempt is malformed; the retry succeeds, and the
    # model output remains a draft until the user confirms/corrects it.
    current = client.get(trip_path).json()
    failed = client.post(paths[1] + "/extract", json={
        "expected_revision": current["revision"], "expected_input_revision": 1,
    })
    assert failed.status_code == 200 and failed.json()["extraction_state"] == "failed"
    current = client.get(trip_path).json()
    extracted = client.post(paths[1] + "/extract", json={
        "expected_revision": current["revision"], "expected_input_revision": 1,
    })
    assert extracted.status_code == 200 and extracted.json()["extraction_state"] == "succeeded"
    draft = extracted.json()["draft"]
    assert draft["facts"]["beds"]["confirmed_by_user"] is False

    # Build full reviewed snapshots. Source facts from imported/extracted data
    # are explicitly confirmed; user edits fill context that sources do not give.
    current = client.get(trip_path).json()
    cedar_edits = quote_edits("1010.00") | {
        "pets.allowed": known(True), "pets.max_count": known(2), "pets.restrictions": known(""),
        "pets.fee": known("50.00"), "pets.fee_currency": known("CAD"),
        "amenity_completeness": known("complete"), "cancellation": {"state": "unknown"},
    }
    # Keep the Actor's captured total as a sourced confirmation; fill quote
    # context that the Actor does not establish with explicit user edits.
    del cedar_edits["quote.total"]
    cedar = client.patch(paths[0] + "/facts", json=review_payload(
        current["revision"], 1, edits=cedar_edits,
        confirm_paths=["title", "max_humans", "bedrooms", "beds", "quote.total", "amenities.wifi",
                       "amenities.free-driveway-parking", "amenities.private-sauna"],
    ))
    assert cedar.status_code == 200, cedar.text

    current = client.get(trip_path).json()
    maple_edits = quote_edits("900.00") | {
        "max_humans": known(4), "bedrooms": known(2), "pets.allowed": known(True),
        "pets.max_count": known(1), "pets.restrictions": known(""), "pets.fee": known("30.00"),
        "pets.fee_currency": known("CAD"), "amenity_completeness": known("complete"),
    }
    maple = client.patch(paths[1] + "/facts", json=review_payload(
        current["revision"], 1, edits=maple_edits,
        confirm_paths=["title", "beds", "amenities.wifi"], draft_attempt_id=extracted.json()["draft_attempt_id"],
    ))
    assert maple.status_code == 200, maple.text

    current = client.get(trip_path).json()
    willow_edits = quote_edits("800.00", guests=2, pets=0, fee_completeness="unknown", pet_fee="excluded") | {
        "max_humans": known(6), "bedrooms": known(2), "beds": known(3),
        "pets.allowed": known(True), "pets.max_count": known(2), "pets.restrictions": known(""),
        "pets.fee": known("40.00"), "pets.fee_currency": known("CAD"),
        "amenity_completeness": known("incomplete"),
        # Retain the raw wording's distinct concept; no Wi-Fi alias is approved.
        "amenities.wireless-internet": {"state": "present", "source_wording": "Wireless internet"},
        "amenities.kitchen": {"state": "present", "source_wording": "Kitchen"},
        "amenities.outdoor-shower": {"state": "present", "source_wording": "Outdoor shower"},
        "amenities.free-parking": {"state": "conditional", "source_wording": "Free parking",
                                    "conditions": "Host confirmation has not been obtained."},
    }
    willow = client.patch(paths[2] + "/facts", json=review_payload(current["revision"], 1, edits=willow_edits))
    assert willow.status_code == 200, willow.text
    willow_facts = client.get(paths[2] + "/facts").json()["snapshot"]
    assert "wireless-internet" in willow_facts["amenities"] and "wifi" not in willow_facts["amenities"]

    # Explicitly choose a catalog amenity; score choices are not dealbreakers.
    current_trip = client.get(trip_path).json()
    catalog = client.get(f"{trip_path}/preferences")
    assert catalog.status_code == 200 and catalog.json()["review_complete"]
    preference = client.put(f"{trip_path}/preferences", json={
        "expected_revision": current_trip["revision"], "union_revision": catalog.json()["union_revision"],
        "valued_amenities": ["wifi"],
    })
    assert preference.status_code == 200, preference.text

    before = client.post(f"{trip_path}/compare")
    assert before.status_code == 200, before.text
    by_id = {row["listing_id"]: row for row in before.json()["listings"]}
    assert by_id[entries[0]["listing_id"]]["eligibility"] == "eligible"
    assert by_id[entries[1]["listing_id"]]["eligibility"] == "ineligible"
    assert by_id[entries[2]["listing_id"]]["eligibility"] == "needs_verification"
    assert by_id[entries[2]["listing_id"]]["components"]["amenities"]["status"] == "unknown"

    # Relax a hard bed minimum; recomparison reads saved facts and invokes no provider.
    current_trip = client.get(trip_path).json()
    edited = client.patch(trip_path, json={"expected_revision": current_trip["revision"], "min_beds": 2})
    assert edited.status_code == 200, edited.text
    after = client.post(f"{trip_path}/compare")
    assert after.status_code == 200, after.text
    refreshed = {row["listing_id"]: row for row in after.json()["listings"]}
    assert refreshed[entries[1]["listing_id"]]["eligibility"] == "eligible"
    assert gemini.calls == 2

    return {
        "trip_id": current_trip["trip_id"],
        "entries": [{"listing_id": row["listing_id"], "eligibility": row["eligibility"],
                     "comparable_total": row["comparable_total"]} for row in after.json()["listings"]],
        "fake_gemini_calls": gemini.calls,
        "fake_apify_calls": len(apify.calls),
        "live_provider_calls": 0,
        "note": "Synthetic acceptance only; fake provider outputs do not measure model accuracy or live access.",
    }
