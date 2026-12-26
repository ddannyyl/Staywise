from fastapi.testclient import TestClient

from app.main import create_app
from app.services.apify import ApifyImporter
from app.services.gemini import GeminiExtractor


def test_application_factory_mounts_persisted_extraction_and_disabled_provider(tmp_path):
    app = create_app(
        tmp_path / "staywise.db",
        importer=ApifyImporter(None),
        extractor=GeminiExtractor(None, free_extraction_enabled=False),
    )
    with TestClient(app) as client:
        created = client.post("/api/v1/trips", json={
            "check_in": "2031-07-10", "check_out": "2031-07-14", "guests": 2,
            "total_budget": "500.00", "currency": "CAD",
        })
        assert created.status_code == 201, created.text
        trip = created.json()
        trip_path = f"/api/v1/trips/{trip['trip_id']}"
        saved = client.put(f"{trip_path}/shortlist", json={
            "expected_revision": trip["revision"],
            "urls": [f"https://www.airbnb.com/rooms/{room}" for room in (301, 302)],
        })
        assert saved.status_code == 200, saved.text
        entry = saved.json()["entries"][0]
        listing_path = f"{trip_path}/listings/{entry['listing_id']}"
        pasted = client.post(f"{listing_path}/text", json={
            "expected_revision": saved.json()["revision"], "text": "Listing text",
        })
        assert pasted.status_code == 201, pasted.text

        result = client.post(f"{listing_path}/extract", json={
            "expected_revision": pasted.json()["revision"], "expected_input_revision": 1,
        })
        assert result.status_code == 200, result.text
        assert result.json()["extraction_state"] == "blocked"
        assert result.json()["attempt"]["failure"]["code"] == "GEMINI_FREE_EXTRACTION_DISABLED"
        trip_after = client.get(trip_path)
        assert trip_after.status_code == 200, trip_after.text
        assert trip_after.json()["entries"][0]["extraction_state"] == "blocked"
        assert client.get(f"{listing_path}/extract?input_revision=1").status_code == 200
