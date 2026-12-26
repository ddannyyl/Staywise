"""Offline routing contract tests. Every provider interaction is fake."""

import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.trip import Coordinates
from app.services.apify_facts import normalize_import
from app.services.apify import ImportProblem
from app.services.routing import HTTPSHeiGITTransport, HeiGITRoutingProvider, RoutingProblem


ORIGIN_A = {"latitude": "43.4", "longitude": "-80.5", "precision": "exact"}
ORIGIN_B = {"latitude": "43.41", "longitude": "-80.51", "precision": "exact"}
DEST = {"latitude": "43.5", "longitude": "-80.6", "precision": "exact"}
BASE = "/api/v1/trips"


class FakeHeiGIT:
    def __init__(self):
        self.calls = []
        self.features = [{
            "properties": {"label": "Waterloo, Ontario"},
            "geometry": {"type": "Point", "coordinates": [-80.52, 43.47]},
        }]
        self.durations = [[120.0], [None]]
        self.distances = [[1500.0], [None]]
        self.before_matrix = None
        self.matrix_error = None

    def request(self, method, path, *, query=None, payload=None):
        self.calls.append((method, path, query, payload))
        if method == "GET" and path == "/pelias/v1/search":
            return {"features": self.features}
        if method == "POST" and path == "/openrouteservice/v2/matrix/driving-car":
            if self.before_matrix:
                self.before_matrix()
            if self.matrix_error:
                raise self.matrix_error
            return {"durations": self.durations, "distances": self.distances}
        raise AssertionError(f"Unexpected provider request {method} {path}")


def make_trip(client):
    response = client.post(BASE, json={
        "check_in": "2031-07-10", "check_out": "2031-07-14", "guests": 2,
        "total_budget": "500.00", "currency": "CAD",
    })
    assert response.status_code == 201, response.text
    trip = response.json()
    path = f"{BASE}/{trip['trip_id']}"
    response = client.put(path + "/shortlist", json={
        "expected_revision": trip["revision"],
        "urls": ["https://airbnb.com/rooms/301", "https://airbnb.com/rooms/302"],
    })
    assert response.status_code == 200, response.text
    trip = response.json()
    for entry in trip["entries"]:
        saved = client.post(f"{path}/listings/{entry['listing_id']}/text", json={
            "expected_revision": trip["revision"], "text": "Synthetic listing content.",
        })
        assert saved.status_code == 201, saved.text
        trip = client.get(path).json()
    return path, trip


def update_destination(client, path, trip):
    response = client.patch(path, json={
        "expected_revision": trip["revision"],
        "target_destination": {"label": "Waterloo", "coordinates": DEST, "confirmed_by_user": True},
        "target_driving_minutes": "60",
    })
    assert response.status_code == 200, response.text
    return response.json()


def save_coordinates(client, path, trip, listing_id, coordinates):
    response = client.patch(f"{path}/listings/{listing_id}/facts", json={
        "expected_revision": trip["revision"], "expected_input_revision": 1,
        "edits": {"coordinates": {"state": "known", "value": coordinates}},
    })
    assert response.status_code == 200, response.text
    return client.get(path).json()


def test_destination_candidates_are_bounded_and_never_saved(tmp_path):
    fake = FakeHeiGIT()
    app = create_app(tmp_path / "routing.db", route_provider=HeiGITRoutingProvider(fake))
    with TestClient(app) as client:
        path, trip = make_trip(client)
        response = client.post(path + "/destination-candidates", json={"label": "Waterloo"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["candidates"][0]["coordinates"]["precision"] == "unknown"
        assert client.get(path).json()["requirements"]["target_destination"] is None
        assert len(fake.calls) == 1
        assert fake.calls[0][2] == {"text": "Waterloo", "size": 5}


def test_matrix_batch_persists_per_entry_units_nulls_and_survives_restart(tmp_path):
    database_path = tmp_path / "routing.db"
    fake = FakeHeiGIT()
    app = create_app(database_path, route_provider=HeiGITRoutingProvider(fake))
    with TestClient(app) as client:
        path, trip = make_trip(client)
        trip = update_destination(client, path, trip)
        ids = [entry["listing_id"] for entry in trip["entries"]]
        trip = save_coordinates(client, path, trip, ids[0], ORIGIN_A)
        trip = save_coordinates(client, path, trip, ids[1], ORIGIN_B)
        route_response = client.post(path + "/route-estimates", json={"expected_revision": trip["revision"]})
        assert route_response.status_code == 200, route_response.text
        outcomes = route_response.json()["outcomes"]
        assert [outcome["listing_id"] for outcome in outcomes] == ids
        assert outcomes[0]["minutes"] == "2"
        assert outcomes[0]["km"] == "1.5"
        assert outcomes[0]["precision"] == "exact"
        assert outcomes[1]["state"] == "unavailable"
        assert outcomes[1]["reason"] == "unroutable"
        matrix = fake.calls[-1]
        assert matrix[0:2] == ("POST", "/openrouteservice/v2/matrix/driving-car")
        assert matrix[3]["sources"] == ["0", "1"]
        assert matrix[3]["destinations"] == ["2"]
        assert matrix[3]["units"] == "m"
        assert matrix[3]["locations"] == [[Decimal("-80.5"), Decimal("43.4")],
                                           [Decimal("-80.51"), Decimal("43.41")],
                                           [Decimal("-80.6"), Decimal("43.5")]]
        before_compare = len(fake.calls)
        compared = client.post(path + "/compare")
        assert compared.status_code == 200, compared.text
        assert len(fake.calls) == before_compare

    # The successful estimate is local and remains available after reopening SQLite.
    app = create_app(database_path, route_provider=HeiGITRoutingProvider(FakeHeiGIT()))
    with TestClient(app) as client:
        compared = client.post(path + "/compare")
        assert compared.status_code == 200, compared.text
        first = next(item for item in compared.json()["listings"] if item["listing_id"] == ids[0])
        assert first["route"]["minutes"] == "2"


def test_route_attempt_rejects_late_result_after_trip_revision_changes(tmp_path):
    fake = FakeHeiGIT()
    app = create_app(tmp_path / "routing.db", route_provider=HeiGITRoutingProvider(fake))
    with TestClient(app) as client:
        path, trip = make_trip(client)
        trip = update_destination(client, path, trip)
        ids = [entry["listing_id"] for entry in trip["entries"]]
        trip = save_coordinates(client, path, trip, ids[0], ORIGIN_A)
        trip = save_coordinates(client, path, trip, ids[1], ORIGIN_B)

        def mutate_trip_during_provider_call():
            current = client.get(path).json()
            response = client.patch(path, json={
                "expected_revision": current["revision"], "optional_preferences_text": "changed while routing",
            })
            assert response.status_code == 200

        fake.before_matrix = mutate_trip_during_provider_call
        response = client.post(path + "/route-estimates", json={"expected_revision": trip["revision"]})
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "ROUTE_BASIS_CHANGED"
        with app.state.routes.database.transaction() as session:
            from app.models.routes import RouteEstimateRecord
            assert session.get(RouteEstimateRecord, __import__("uuid").UUID(ids[0])) is None


def test_route_invalidation_target_reuse_and_provider_failure_preserve_previous_route(tmp_path):
    fake = FakeHeiGIT()
    app = create_app(tmp_path / "routing.db", route_provider=HeiGITRoutingProvider(fake))
    with TestClient(app) as client:
        path, trip = make_trip(client)
        trip = update_destination(client, path, trip)
        ids = [entry["listing_id"] for entry in trip["entries"]]
        trip = save_coordinates(client, path, trip, ids[0], ORIGIN_A)
        trip = save_coordinates(client, path, trip, ids[1], ORIGIN_B)
        route_response = client.post(path + "/route-estimates", json={"expected_revision": trip["revision"]})
        assert route_response.status_code == 200, route_response.text
        original = route_response.json()["outcomes"][0]
        provider_calls = len(fake.calls)

        # Target-only edits reuse the dependency-matching saved estimate.
        trip = client.patch(path, json={
            "expected_revision": trip["revision"], "target_driving_minutes": "90",
        }).json()
        compared = client.post(path + "/compare").json()
        first = next(item for item in compared["listings"] if item["listing_id"] == ids[0])
        assert first["route"]["minutes"] == original["minutes"]
        assert len(fake.calls) == provider_calls

        # A failed explicit refresh does not replace the previous successful estimate.
        fake.matrix_error = RoutingProblem("provider_quota_exceeded")
        failed = client.post(path + "/route-estimates", json={"expected_revision": trip["revision"]})
        assert failed.status_code == 200, failed.text
        assert failed.json()["outcomes"][0]["reason"] == "provider_quota_exceeded"
        compared = client.post(path + "/compare").json()
        first = next(item for item in compared["listings"] if item["listing_id"] == ids[0])
        assert first["route"]["state"] == "available"
        assert first["route"]["minutes"] == original["minutes"]

        fake.matrix_error = None
        changed_destination = {"latitude": "43.55", "longitude": "-80.65", "precision": "exact"}
        trip = client.patch(path, json={
            "expected_revision": trip["revision"],
            "target_destination": {"label": "Changed", "coordinates": changed_destination,
                                   "confirmed_by_user": True},
        }).json()
        compared = client.post(path + "/compare").json()
        first = next(item for item in compared["listings"] if item["listing_id"] == ids[0])
        assert first["route"]["state"] == "stale"

        # Recalculate after destination change, then edit the reviewed origin.
        refreshed = client.post(path + "/route-estimates", json={"expected_revision": trip["revision"]})
        assert refreshed.status_code == 200, refreshed.text
        trip = client.get(path).json()
        edited = {"latitude": "43.42", "longitude": "-80.52", "precision": "exact"}
        trip = save_coordinates(client, path, trip, ids[0], edited)
        compared = client.post(path + "/compare").json()
        first = next(item for item in compared["listings"] if item["listing_id"] == ids[0])
        assert first["route"]["state"] == "stale"


def test_provider_disabled_is_per_listing_and_apify_coordinates_remain_approximate():
    provider = HeiGITRoutingProvider(None, disabled_code="provider_disabled")
    with pytest.raises(RoutingProblem, match="provider_disabled"):
        provider.matrix([Coordinates(**ORIGIN_A)], Coordinates(**DEST))

    normalized = normalize_import([{
        "id": "301", "url": "https://www.airbnb.com/rooms/301",
        "coordinates": {"latitude": 43.4, "longitude": -80.5},
    }], "301", 1)
    coordinate_fact = normalized.facts.coordinates
    assert coordinate_fact.value.latitude == Decimal("43.4")
    assert coordinate_fact.value.precision == "approximate"
    assert coordinate_fact.json_pointer == "/coordinates"


def test_matrix_malformed_row_is_isolated_and_candidate_overflow_is_rejected():
    fake = FakeHeiGIT()
    provider = HeiGITRoutingProvider(fake)
    fake.durations = [[60], []]
    fake.distances = [[1000], [2000]]
    values, malformed = provider.matrix([Coordinates(**ORIGIN_A), Coordinates(**ORIGIN_B)], Coordinates(**DEST))
    assert values[0] == (Decimal("1"), Decimal("1.0"))
    assert values[1] is None
    assert malformed == [1]
    fake.features = [{
        "properties": {"label": "x" * 501}, "geometry": {"coordinates": [0, 0]},
    }]
    candidates, issues = provider.candidates("Waterloo")
    assert candidates == []
    assert issues == [{"index": 0, "code": "invalid_candidate"}]


def test_https_transport_serializes_decimal_coordinates_as_json_numbers(monkeypatch):
    calls = {}

    class Response:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return None
        def read(self, _limit):
            return b"{}"

    class Connection:
        def __init__(self, host, timeout):
            calls["host"] = host
            calls["timeout"] = timeout
        def request(self, method, path, body=None, headers=None):
            calls.update(method=method, path=path, body=body, headers=headers)
        def getresponse(self):
            return Response()
        def close(self):
            pass

    monkeypatch.setattr("app.services.routing.http.client.HTTPSConnection", Connection)
    transport = HTTPSHeiGITTransport("secret-test-token")
    result = transport.request("POST", "/matrix", payload={
        "locations": [[Decimal("-80.5123456789"), Decimal("43.40000001")]],
    })
    assert result == {}
    assert calls["host"] == "api.heigit.org"
    assert calls["headers"]["Authorization"] == "secret-test-token"
    body = calls["body"].decode("utf-8")
    parsed = json.loads(body, parse_float=Decimal)
    assert parsed["locations"] == [[Decimal("-80.5123456789"), Decimal("43.40000001")]]
    assert '"-80.5123456789"' not in body
