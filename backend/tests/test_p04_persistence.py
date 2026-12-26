import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.trips import InputView
from app.domain.validation import validate_evidence
from app.main import create_app
from app.models.shortlist import ImportAttemptRecord, ImportedInputRecord, ListingEntryRecord, ListingInputRecord
from app.schemas.listing import ListingFacts
from app.services.apify import ACTOR, ApifyHTTPError, ApifyImporter, HTTPSApifyTransport, ImportProblem

TRIPS = "/api/v1/trips"
ROOMS = [
    "https://www.airbnb.ca/rooms/101?ref=private-user-query#photos",
    "https://airbnb.com/rooms/102",
    "https://www.airbnb.com/rooms/103/",
]
CHECK_IN = (date.today() + timedelta(days=90)).isoformat()
CHECK_OUT = (date.today() + timedelta(days=94)).isoformat()
REQUIREMENTS = {
    "guests": 4, "pets": 1, "min_bedrooms": 2, "min_beds": 3,
    "check_in": CHECK_IN, "check_out": CHECK_OUT, "total_budget": "1000.00", "currency": "CAD",
}
RUN_PATH = "/v2/actor-runs/fakeRun101"


class FakeApify:
    def __init__(self):
        self.calls = []
        self.tier = "FREE"
        self.usage = Decimal("0.1")
        self.limit = Decimal("5")
        self.run_failure = None
        self.output_failure = None
        self.cleanup_failure = None
        self.before_dataset = None
        self.before_cleanup = None
        self.initial_run_status = "SUCCEEDED"
        self.poll_status = "SUCCEEDED"
        self.build_id = "fakeBuild1"
        self.run_id = "fakeRun101"
        self.cleanup_metadata = {
            "status": "SUCCEEDED",
            "defaultDatasetId": "defaultDataset",
            "defaultKeyValueStoreId": "defaultStore",
            "defaultRequestQueueId": "defaultQueue",
            "storageIds": {
                "datasets": {"default": "defaultDataset"},
                "keyValueStores": {"default": "defaultStore"},
                "requestQueues": {"default": "defaultQueue"},
            },
        }
        self.row = {
            "id": "101", "url": "https://www.airbnb.com/rooms/101",
            "title": "Fictional Lakeview Loft", "bedrooms": 2, "personCapacity": 4,
            "beds": 3, "amenityList": ["Wi-Fi", "Kayaks", "Parking (paid)", "No pool"],
            "price": {"total": Decimal("480.12"), "perNight": 120, "checkIn": CHECK_IN, "checkOut": CHECK_OUT},
            "host": {"private_test_marker": "discard-this-host"},
            "reviews": [{"text": "discard-this-review"}],
            "images": ["https://untrusted.example/should-never-fetch.png"],
        }

    def request(self, method, path, *, query=None, payload=None):
        self.calls.append((method, path, query, payload))
        run_path = f"/v2/actor-runs/{self.run_id}"
        if method == "GET" and path == "/v2/users/me":
            return {"data": {
                "isPaying": self.tier != "FREE",
                "plan": {"tier": self.tier, "monthlyUsageCreditsUsd": 5, "monthlyBasePriceUsd": 0},
            }}
        if method == "GET" and path == "/v2/users/me/limits":
            return {"data": {"limits": {"maxMonthlyUsageUsd": self.limit}, "current": {"monthlyUsageUsd": self.usage}}}
        if method == "POST" and path == f"/v2/actors/{ACTOR}/runs":
            if self.run_failure:
                raise self.run_failure
            return {"data": {"id": self.run_id, "buildId": self.build_id, "status": self.initial_run_status}}
        if method == "GET" and path == run_path + "/dataset/items":
            if self.before_dataset:
                self.before_dataset()
            if self.output_failure:
                raise self.output_failure
            return [self.row]
        if method == "GET" and path == run_path:
            if query and "waitForFinish" in query:
                return {"data": {"status": self.poll_status}}
            return {"data": self.cleanup_metadata}
        if method == "DELETE" and path in {
            run_path, run_path + "/dataset", run_path + "/key-value-store", run_path + "/request-queue",
        }:
            if self.before_cleanup:
                self.before_cleanup()
            if path == self.cleanup_failure:
                raise ApifyHTTPError(403)
            return None
        raise AssertionError(f"Unexpected provider call {method} {path}")


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("P04 tests must inject a fake provider")

    monkeypatch.setattr("app.services.apify.http.client.HTTPSConnection", blocked)


@pytest.fixture
def local_app(tmp_path):
    return create_app(tmp_path / "staywise.db", importer=ApifyImporter(None))


def new_trip(client, *, urls=None):
    response = client.post(TRIPS, json=REQUIREMENTS)
    assert response.status_code == 201, response.text
    trip = response.json()
    trip_path = f"{TRIPS}/{trip['trip_id']}"
    if urls is not None:
        response = client.put(trip_path + "/shortlist", json={"expected_revision": 1, "urls": urls})
        assert response.status_code == 200, response.text
        trip = response.json()
    return trip_path, trip


def listing_path(trip_path, entry):
    return f"{trip_path}/listings/{entry['listing_id']}"


def test_trip_shortlist_and_paste_reload_with_independent_history(tmp_path):
    path = tmp_path / "staywise.db"
    original = "  Two bedrooms. Café.\r\nFirst source.  "
    with TestClient(create_app(path, importer=ApifyImporter(None))) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        assert trip["revision"] == 2
        assert [entry["original_url"] for entry in trip["entries"]] == ROOMS
        assert len({entry["listing_id"] for entry in trip["entries"]}) == 3
        first, second, third = trip["entries"]
        first_path = listing_path(trip_path, first)
        response = client.post(first_path + "/text", json={"expected_revision": 2, "text": original})
        assert response.status_code == 201
        initial = response.json()
        assert initial["input"]["text"] == original
        assert initial["input"]["sha256"] == sha256(original.encode()).hexdigest()
        assert initial["input"]["revision"] == 1
        assert initial["entry"]["import_state"] == "not_requested"
        assert initial["entry"]["review_state"] == "required"
        assert initial["entry"]["extraction_state"] == "not_requested"
        assert initial["imported_facts"] is None

        changed_url = "https://airbnb.ca/rooms/000101?change=1"
        response = client.put(
            trip_path + "/shortlist", json={"expected_revision": 3, "urls": [ROOMS[2], changed_url]},
        )
        assert response.status_code == 200
        assert [entry["listing_id"] for entry in response.json()["entries"]] == [third["listing_id"], first["listing_id"]]
        assert client.get(listing_path(trip_path, second)).status_code == 404
        response = client.patch(trip_path, json={"expected_revision": 4, "guests": 5, "total_budget": "1200.45"})
        assert response.status_code == 200, response.text
        assert response.json()["requirements"]["total_budget"] == "1200.45"
        response = client.post(first_path + "/text", json={"expected_revision": 5, "text": "New source"})
        assert response.status_code == 201
        assert response.json()["input"]["revision"] == 2
        assert response.json()["input"]["input_id"] != initial["input"]["input_id"]

    restarted = create_app(path, importer=ApifyImporter(None))
    with TestClient(restarted) as client:
        trip = client.get(trip_path).json()
        assert trip["revision"] == 6
        assert trip["requirements"]["guests"] == 5
        assert trip["requirements"]["pets"] == 1
        assert trip["entries"][1]["original_url"] == changed_url
        assert client.get(first_path).json()["input"]["text"] == "New source"
        response = client.put(trip_path + "/shortlist", json={"expected_revision": 6, "urls": ROOMS})
        assert response.json()["entries"][1]["listing_id"] == second["listing_id"]
        with restarted.state.shortlist.database.transaction() as session:
            assert list(session.scalars(select(ListingInputRecord.text).order_by(ListingInputRecord.revision))) == [
                original, "New source",
            ]
        response = client.delete(trip_path, params={"expected_revision": 7})
        assert response.status_code == 200
        assert response.json()["remote_cleanup_incomplete"] is False
        assert client.get(trip_path).status_code == 404
        with restarted.state.shortlist.database.transaction() as session:
            for record_type in (ListingEntryRecord, ListingInputRecord, ImportAttemptRecord):
                assert session.scalar(select(func.count()).select_from(record_type)) == 0


def test_shortlist_limits_duplicate_and_url_validation_are_atomic(local_app):
    with TestClient(local_app) as client:
        trip_path, _ = new_trip(client)
        urls = [f"https://www.airbnb.com/rooms/{room}" for room in range(1, 11)]
        route = trip_path + "/shortlist"
        response = client.put(route, json={"expected_revision": 1, "urls": urls})
        assert response.status_code == 200
        assert len(response.json()["entries"]) == 10
        for bad_urls in (
            urls[:1], urls + ["https://www.airbnb.com/rooms/11"],
            [urls[0], "https://airbnb.ca/rooms/0001?abc=def"],
            [urls[0], "https://airbnb.com.untrusted.example/rooms/12"],
            [urls[0], "https://airbnb.com@untrusted.example/rooms/12"],
            [urls[0], "https://airbnb.com:443/rooms/12"],
        ):
            response = client.put(route, json={"expected_revision": 2, "urls": bad_urls})
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "VALIDATION_ERROR"
            if "0001" in bad_urls[-1]:
                assert response.json()["error"]["issues"][0]["message"] == "duplicate room at conflicting indexes 0 and 1"
        assert client.get(trip_path).json()["revision"] == 2
        assert client.put(route, json={"expected_revision": 2, "urls": urls[:2]}).status_code == 200


def test_trip_patches_and_request_validation(local_app):
    with TestClient(local_app) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])
        for changes in (
            {"check_out": CHECK_IN}, {"guests": None}, {"guests": True}, {"pets": -1},
            {"unrecognized": 1}, {"total_budget": 1.5}, {"currency": "JPY", "total_budget": "42.22"},
            {"optional_preferences_text": "x" * 4001}, {"min_beds": 2**31},
        ):
            response = client.patch(trip_path, json={"expected_revision": 2, **changes})
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "VALIDATION_ERROR"
        assert client.patch(trip_path, json={"expected_revision": 2, "valued_amenities": ["wifi"]}).json()[
            "error"
        ]["code"] == "AMENITIES_REQUIRE_REVIEW"
        stale = client.patch(trip_path, json={"expected_revision": 1, "guests": 5})
        assert stale.status_code == 409
        assert stale.json()["revision"] == 2
        assert stale.json()["error"]["code"] == "STALE_REVISION"
        for malformed in (b"{", b"\xff"):
            response = client.post(first + "/text", content=malformed, headers={"content-type": "application/json"})
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "MALFORMED_JSON"
        response = client.post(first + "/text", content=b"a" * (1024 * 1024 + 1))
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "BODY_TOO_LARGE"
        for bad_text in (" ", "雪" * 100001):
            response = client.post(first + "/text", json={"expected_revision": 2, "text": bad_text})
            assert response.status_code == 422
            assert response.json()["error"]["fields"] == ["text"]
        assert client.get(first).json()["input"] is None
        response = client.post(first + "/text", json={"expected_revision": 2, "text": "雪" * 100000})
        assert response.status_code == 201
        assert len(response.json()["input"]["text"]) == 100000


def test_concurrent_writes_allow_one_matching_revision(local_app):
    with TestClient(local_app) as client, ThreadPoolExecutor(max_workers=2) as pool:
        trip_path, _ = new_trip(client)
        responses = list(pool.map(
            lambda guests: client.patch(trip_path, json={"expected_revision": 1, "guests": guests}),
            [5, 6],
        ))
        assert sorted(response.status_code for response in responses) == [200, 409]
        assert client.get(trip_path).json()["revision"] == 2


def test_import_normalizes_only_review_candidates_and_cleans_after_save(tmp_path):
    fake = FakeApify()
    fake.initial_run_status = "RUNNING"
    app = create_app(tmp_path / "staywise.db", importer=ApifyImporter(fake, free_import_enabled=True))
    with TestClient(app) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])

        def verify_saved():
            assert client.get(first).json()["entry"]["input_state"] == "saved"

        fake.before_cleanup = verify_saved
        response = client.post(first + "/import", json={"expected_revision": 2})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["revision"] == 3
        assert result["entry"]["import_state"] == "succeeded"
        assert result["entry"]["remote_cleanup_state"] == "deleted"
        assert result["entry"]["provider_build_id"] == "fakeBuild1"
        assert result["entry"]["review_state"] == "required"
        assert "fakeRun101" not in response.text
        assert "discard-this-" not in response.text

        source = InputView.model_validate(result["input"])
        facts = ListingFacts.model_validate(result["imported_facts"])
        assert source.source == "apify_import"
        assert facts.max_humans.value == 4
        assert facts.bedrooms.value == 2
        assert facts.beds.value == 3
        assert facts.amenities["wifi"].state == "present"
        assert facts.amenities["parking-paid"].state == "unknown"
        assert facts.amenities["no-pool"].state == "unknown"
        assert facts.amenity_completeness.value is None
        assert facts.quote.total.value == Decimal("480.12")
        assert facts.quote.check_in.value.isoformat() == CHECK_IN
        assert facts.quote.check_out.value.isoformat() == CHECK_OUT
        for unsupported in (
            facts.quote.guests, facts.quote.currency, facts.quote.pets,
            facts.quote.fee_completeness, facts.quote.pet_fee_applicability, facts.pets.allowed,
        ):
            assert unsupported.value is None and unsupported.state == "unknown"
        for fact in [facts.title, facts.beds, facts.max_humans, facts.quote.total, facts.amenities["wifi"]]:
            validate_evidence(fact, source)
            assert not fact.supported

        launch = next(call for call in fake.calls if call[0] == "POST")
        assert launch[1] == f"/v2/actors/{ACTOR}/runs"
        assert launch[2]["maxTotalChargeUsd"] == "0.01"
        assert launch[2]["forcePermissionLevel"] == "LIMITED_PERMISSIONS"
        assert launch[3]["urls"] == ["https://www.airbnb.com/rooms/101"]
        assert launch[3]["adults"] == 4 and launch[3]["children"] == 0 and launch[3]["pets"] == 1
        assert launch[3]["currency"] == "CAD" and launch[3]["checkIn"] == CHECK_IN
        assert launch[3]["includeReviews"] is False
        assert launch[3]["includeCalendar"] is False
        assert "private-user-query" not in repr(fake.calls)
        assert [call[1] for call in fake.calls if call[0] == "DELETE"] == [
            RUN_PATH + "/dataset", RUN_PATH + "/key-value-store", RUN_PATH + "/request-queue", RUN_PATH,
        ]
        assert client.get(listing_path(trip_path, trip["entries"][1])).json()["input"] is None

    with TestClient(create_app(tmp_path / "staywise.db", importer=ApifyImporter(None))) as client:
        observed = client.get(first).json()
        assert observed == result


@pytest.mark.parametrize(
    ("case", "expected_code", "attempted_launch"),
    [
        ("no-token", "APIFY_NOT_CONFIGURED", False),
        ("not-enabled", "APIFY_FREE_USAGE_UNVERIFIED", False),
        ("paid", "APIFY_FREE_USAGE_UNVERIFIED", False),
        ("high-limit", "APIFY_FREE_USAGE_UNVERIFIED", False),
        ("quota", "APIFY_FREE_LIMIT", False),
        ("too-many-guests", "IMPORT_CONTEXT_UNRESOLVED", False),
        ("provider-quota", "APIFY_FREE_LIMIT", True),
        ("rate-limit", "APIFY_RATE_LIMIT", True),
        ("offline-start", "PROVIDER_OUTCOME_UNKNOWN", True),
        ("oversized", "PROVIDER_OUTPUT_TOO_LARGE", True),
        ("mismatch", "PROVIDER_OUTPUT_INVALID", True),
        ("malformed-unicode", "PROVIDER_OUTPUT_INVALID", True),
    ],
)
def test_import_failures_keep_sibling_input_and_offer_paste(tmp_path, case, expected_code, attempted_launch):
    fake = FakeApify()
    if case == "paid":
        fake.tier = "STARTER"
    elif case == "high-limit":
        fake.limit = Decimal("6")
    elif case == "quota":
        fake.usage = Decimal("4.999")
    elif case == "provider-quota":
        fake.run_failure = ApifyHTTPError(403, "limit-reached")
    elif case == "rate-limit":
        fake.run_failure = ApifyHTTPError(429)
    elif case == "offline-start":
        fake.run_failure = ImportProblem("PROVIDER_UNAVAILABLE")
    elif case == "oversized":
        fake.output_failure = ImportProblem("PROVIDER_OUTPUT_TOO_LARGE")
    elif case == "mismatch":
        fake.row["id"] = "999"
    elif case == "malformed-unicode":
        fake.row["title"] = "Bad Unicode \ud800"
    importer = ApifyImporter(None if case == "no-token" else fake, free_import_enabled=case != "not-enabled")
    with TestClient(create_app(tmp_path / "staywise.db", importer=importer)) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])
        sibling = listing_path(trip_path, trip["entries"][1])
        response = client.post(sibling + "/text", json={"expected_revision": 2, "text": "Retain this sibling."})
        assert response.status_code == 201
        sibling_input = response.json()["input"]
        revision = 3
        if case == "too-many-guests":
            assert client.patch(trip_path, json={"expected_revision": revision, "guests": 17}).status_code == 200
            revision += 1
        response = client.post(first + "/import", json={"expected_revision": revision})
        assert response.status_code == 200
        result = response.json()
        assert result["revision"] == revision
        assert result["input"] is None
        assert result["entry"]["failure"]["code"] == expected_code
        assert "paste_text" in result["entry"]["failure"]["recovery"]
        assert (any(call[0] == "POST" for call in fake.calls)) is attempted_launch
        assert client.get(sibling).json()["input"] == sibling_input
        recovered = client.post(first + "/text", json={"expected_revision": revision, "text": "Manual recovery."})
        assert recovered.status_code == 201
        assert recovered.json()["entry"]["input_state"] == "saved"
        assert recovered.json()["entry"]["failure"]["code"] == expected_code


def test_new_paste_wins_over_pending_import(tmp_path):
    fake = FakeApify()
    app = create_app(tmp_path / "staywise.db", importer=ApifyImporter(fake, free_import_enabled=True))
    with TestClient(app) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])

        def save_while_importing():
            assert client.get(first).json()["entry"]["import_state"] == "running"
            already_running = client.post(first + "/import", json={"expected_revision": 2})
            assert already_running.status_code == 409
            assert already_running.json()["error"]["code"] == "IMPORT_IN_PROGRESS"
            response = client.post(first + "/text", json={"expected_revision": 2, "text": "Newer user input."})
            assert response.status_code == 201

        fake.before_dataset = save_while_importing
        response = client.post(first + "/import", json={"expected_revision": 2})
        assert response.status_code == 200
        result = response.json()
        assert result["revision"] == 3
        assert result["input"]["source"] == "pasted_text"
        assert result["input"]["text"] == "Newer user input."
        assert result["entry"]["failure"]["code"] == "IMPORT_INPUT_CHANGED"
        assert result["entry"]["remote_cleanup_state"] == "deleted"


def test_failed_cleanup_does_not_rollback_import(tmp_path):
    fake = FakeApify()
    fake.cleanup_failure = RUN_PATH + "/dataset"
    app = create_app(tmp_path / "staywise.db", importer=ApifyImporter(fake, free_import_enabled=True))
    with TestClient(app) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])
        response = client.post(first + "/import", json={"expected_revision": 2})
        assert response.status_code == 200
        result = response.json()
        assert result["entry"]["remote_cleanup_state"] == "failed"
        assert result["entry"]["import_state"] == "succeeded"
        assert result["input"] is not None
        assert [call[1] for call in fake.calls if call[0] == "DELETE"] == [
            RUN_PATH + "/dataset", RUN_PATH + "/key-value-store", RUN_PATH + "/request-queue",
        ]
        response = client.delete(trip_path, params={"expected_revision": 3})
        assert response.json()["remote_cleanup_incomplete"] is True

def test_decimal_exponent_failure_finalizes_attempt_and_allows_retry(tmp_path, monkeypatch):
    fake = FakeApify()
    invalid_dataset = b'[{"id":"101","price":{"total":1e99999999999999999999999999999}}]'

    class Response:
        def __init__(self, status, raw):
            self.status = status
            self.raw = raw

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, size):
            return self.raw[:size]

    class FakeConnection:
        def __init__(self, host, *, timeout):
            assert host == "api.apify.com"
            assert timeout > 0

        def request(self, method, path, body, headers):
            assert headers["Authorization"] == "Bearer fake-token"
            parsed = urlsplit(path)
            if parsed.path == RUN_PATH + "/dataset/items":
                fake.calls.append((method, parsed.path, None, None))
                self.response = Response(200, invalid_dataset)
                return
            value = fake.request(
                method, parsed.path, query=parse_qs(parsed.query),
                payload=json.loads(body) if body is not None else None,
            )
            self.response = Response(204, b"") if value is None else Response(200, json.dumps(value, default=float).encode())

        def getresponse(self):
            return self.response

        def close(self):
            pass

    monkeypatch.setattr("app.services.apify.http.client.HTTPSConnection", FakeConnection)
    transport = HTTPSApifyTransport("fake-token")
    app = create_app(tmp_path / "staywise.db", importer=ApifyImporter(transport, free_import_enabled=True))
    with TestClient(app) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])
        for _ in range(2):
            response = client.post(first + "/import", json={"expected_revision": 2})
            assert response.status_code == 200, response.text
            entry = response.json()["entry"]
            assert entry["import_state"] == "failed"
            assert entry["failure"]["code"] == "PROVIDER_OUTPUT_INVALID"
            assert entry["import_finished_at"] is not None
            assert entry["remote_cleanup_state"] == "deleted"
        assert sum(call[0] == "POST" for call in fake.calls) == 2


def test_retry_does_not_launch_over_previous_active_run(tmp_path):
    fake = FakeApify()
    fake.initial_run_status = "RUNNING"
    fake.poll_status = "RUNNING"
    fake.cleanup_metadata = {"status": "RUNNING"}
    app = create_app(tmp_path / "staywise.db", importer=ApifyImporter(fake, free_import_enabled=True))
    with TestClient(app) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])
        response = client.post(first + "/import", json={"expected_revision": 2})
        assert response.status_code == 200
        entry = response.json()["entry"]
        assert entry["failure"]["code"] == "PROVIDER_OUTCOME_UNKNOWN"
        assert entry["remote_cleanup_state"] == "failed"
        assert all(call[0] != "DELETE" for call in fake.calls)

        response = client.post(first + "/import", json={"expected_revision": 2})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "APIFY_PREVIOUS_RUN_UNRESOLVED"
        assert response.json()["error"]["recovery"] == ["paste_text", "check_provider_console"]
        assert sum(call[0] == "POST" for call in fake.calls) == 1
        assert client.get(first).json()["entry"]["import_attempt_id"] == entry["import_attempt_id"]
        assert client.post(first + "/text", json={"expected_revision": 2, "text": "Local fallback"}).status_code == 201


@pytest.mark.parametrize("metadata_problem", ["extra-alias", "omitted-storage-ids", "malformed-storage-ids"])
def test_cleanup_retains_run_with_unverified_storage_metadata(tmp_path, metadata_problem):
    fake = FakeApify()
    if metadata_problem == "extra-alias":
        fake.cleanup_metadata["storageIds"]["datasets"]["input-overview"] = "otherDataset"
    elif metadata_problem == "omitted-storage-ids":
        del fake.cleanup_metadata["storageIds"]
    else:
        fake.cleanup_metadata["storageIds"] = []
    app = create_app(tmp_path / "staywise.db", importer=ApifyImporter(fake, free_import_enabled=True))
    with TestClient(app) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])
        response = client.post(first + "/import", json={"expected_revision": 2})
        assert response.status_code == 200, response.text
        entry = response.json()["entry"]
        assert entry["import_state"] == "succeeded"
        assert entry["remote_cleanup_state"] == "failed"
        assert response.json()["input"] is not None
        assert [call[1] for call in fake.calls if call[0] == "DELETE"] == [
            RUN_PATH + "/dataset", RUN_PATH + "/key-value-store", RUN_PATH + "/request-queue",
        ]
        with app.state.shortlist.database.transaction() as session:
            attempt = session.get(ImportAttemptRecord, UUID(entry["import_attempt_id"]))
            assert attempt.run_id == fake.run_id
        assert client.delete(trip_path, params={"expected_revision": 3}).json()["remote_cleanup_incomplete"] is True


@pytest.mark.parametrize("legacy_database", [False, True])
def test_saved_input_provenance_survives_failed_import_retry_and_restart(tmp_path, legacy_database):
    db_path = tmp_path / "staywise.db"
    fake = FakeApify()
    app = create_app(db_path, importer=ApifyImporter(fake, free_import_enabled=True))
    with TestClient(app) as client:
        trip_path, trip = new_trip(client, urls=ROOMS)
        first = listing_path(trip_path, trip["entries"][0])
        success = client.post(first + "/import", json={"expected_revision": 2}).json()
        saved = success["input"]
        assert saved["import_attempt_id"] == success["entry"]["import_attempt_id"]
        assert saved["provider_build_id"] == "fakeBuild1"
        with app.state.shortlist.database.transaction() as session:
            origin = session.get(ImportedInputRecord, UUID(saved["input_id"]))
            assert str(origin.attempt_id) == saved["import_attempt_id"]

        fake.build_id = "fakeBuild2"
        fake.run_id = "fakeRun202"
        fake.output_failure = ImportProblem("PROVIDER_OUTPUT_INVALID")
        response = client.post(first + "/import", json={"expected_revision": 3})
        assert response.status_code == 200, response.text
        failed_retry = response.json()
        assert failed_retry["entry"]["import_state"] == "failed"
        assert failed_retry["entry"]["provider_build_id"] == "fakeBuild2"
        assert failed_retry["entry"]["import_attempt_id"] != saved["import_attempt_id"]
        assert failed_retry["input"] == saved
        if legacy_database:
            with app.state.shortlist.database.transaction(write=True) as session:
                ImportedInputRecord.__table__.drop(session.connection())

    with TestClient(create_app(db_path, importer=ApifyImporter(None))) as client:
        assert client.get(first).json() == failed_retry
