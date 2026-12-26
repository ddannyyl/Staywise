"""Bounded HeiGIT destination search and driving-matrix adapter."""

import http.client
import json
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from typing import Protocol
from urllib.parse import urlencode

from pydantic import ValidationError

from app.schemas.trip import Coordinates

RESPONSE_LIMIT = 2 * 1024 * 1024
HEIGIT_HOST = "api.heigit.org"


class RoutingProblem(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class RoutingTransport(Protocol):
    def request(self, method: str, path: str, *, query: dict | None = None,
                payload: dict | None = None) -> object: ...


class HTTPSHeiGITTransport:
    """Calls only the fixed HeiGIT API host and never follows redirects."""

    def __init__(self, api_key: str):
        self._api_key = api_key

    def request(self, method: str, path: str, *, query: dict | None = None,
                payload: dict | None = None) -> object:
        if query:
            path = f"{path}?{urlencode(query)}"
        headers = {"Accept": "application/json", "Authorization": self._api_key}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = _json_with_decimal_numbers(payload).encode("utf-8")
        conn = http.client.HTTPSConnection(HEIGIT_HOST, timeout=15)
        try:
            conn.request(method, path, body=body, headers=headers)
            with conn.getresponse() as response:
                raw = response.read(RESPONSE_LIMIT + 1)
                status = response.status
        except (OSError, ValueError, http.client.HTTPException):
            raise RoutingProblem("provider_unavailable") from None
        finally:
            conn.close()
        if len(raw) > RESPONSE_LIMIT:
            raise RoutingProblem("provider_response_too_large")
        if status in (401, 403):
            raise RoutingProblem("provider_access_denied")
        if status == 429:
            raise RoutingProblem("provider_quota_exceeded")
        if not 200 <= status < 300:
            raise RoutingProblem("provider_unavailable")
        try:
            return json.loads(raw, parse_float=Decimal, parse_int=Decimal)
        except (ValueError, RecursionError, OverflowError, DecimalException):
            raise RoutingProblem("provider_response_invalid") from None


class HeiGITRoutingProvider:
    def __init__(self, transport: RoutingTransport | None, *, disabled_code: str = "provider_not_configured"):
        self.transport = transport
        self.disabled_code = disabled_code

    def candidates(self, label: str) -> tuple[list[dict], list[dict]]:
        data = self._request("GET", "/pelias/v1/search", query={"text": label, "size": 5})
        features = data.get("features") if isinstance(data, dict) else None
        if not isinstance(features, list):
            raise RoutingProblem("provider_response_invalid")
        candidates, issues = [], []
        for index, feature in enumerate(features[:20]):
            try:
                candidate = self._candidate(feature)
            except (TypeError, ValueError, ValidationError):
                issues.append({"index": index, "code": "invalid_candidate"})
                continue
            if candidate not in candidates and len(candidates) < 5:
                candidates.append(candidate)
        return candidates, issues

    @staticmethod
    def _candidate(feature: object) -> dict:
        if not isinstance(feature, dict):
            raise ValueError
        props = feature.get("properties")
        geometry = feature.get("geometry")
        if not isinstance(props, dict) or not isinstance(geometry, dict):
            raise ValueError
        raw_label = props.get("label") or props.get("name")
        coordinates = geometry.get("coordinates")
        if not isinstance(raw_label, str) or not raw_label.strip() or len(raw_label.strip()) > 500:
            raise ValueError
        if not isinstance(coordinates, list) or len(coordinates) < 2:
            raise ValueError
        # GeoJSON coordinate order is longitude, latitude. Pelias confidence
        # is not a coordinate-precision guarantee, so retain unknown.
        value = Coordinates(latitude=coordinates[1], longitude=coordinates[0], precision="unknown")
        return {"label": raw_label.strip(), "coordinates": value}

    def matrix(self, origins: list[Coordinates], destination: Coordinates) -> tuple[list[tuple[Decimal, Decimal] | None], list[int]]:
        locations = [[origin.longitude, origin.latitude] for origin in origins]
        locations.append([destination.longitude, destination.latitude])
        dest_index = len(origins)
        data = self._request("POST", "/openrouteservice/v2/matrix/driving-car", payload={
            "locations": locations,
            "sources": [str(index) for index in range(len(origins))],
            "destinations": [str(dest_index)],
            "metrics": ["duration", "distance"],
            "units": "m",
        })
        if not isinstance(data, dict):
            raise RoutingProblem("provider_response_invalid")
        durations, distances = data.get("durations"), data.get("distances")
        if not isinstance(durations, list) or not isinstance(distances, list):
            raise RoutingProblem("provider_response_invalid")
        outputs: list[tuple[Decimal, Decimal] | None] = []
        malformed: list[int] = []
        for index in range(len(origins)):
            try:
                duration_row, distance_row = durations[index], distances[index]
                seconds_raw, meters_raw = duration_row[0], distance_row[0]
                if seconds_raw is None or meters_raw is None:
                    outputs.append(None)
                    continue
                seconds = _finite_nonnegative(seconds_raw)
                meters = _finite_nonnegative(meters_raw)
                minutes = (seconds / Decimal(60)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                km = (meters / Decimal(1000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                outputs.append((minutes, km))
            except (IndexError, TypeError, ValueError, ArithmeticError):
                outputs.append(None)
                malformed.append(index)
        return outputs, malformed

    def _request(self, method: str, path: str, *, query: dict | None = None,
                 payload: dict | None = None) -> object:
        if self.transport is None:
            raise RoutingProblem(self.disabled_code)
        return self.transport.request(method, path, query=query, payload=payload)


def _finite_nonnegative(value: object) -> Decimal:
    if value is None:
        raise ValueError
    number = Decimal(str(value))
    if not number.is_finite() or number < 0:
        raise ValueError
    return number


def _json_with_decimal_numbers(value: object) -> str:
    """Encode Decimals as JSON numeric tokens without float conversion."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("JSON numbers must be finite")
        return format(value, "f")
    if value is None or isinstance(value, (bool, int, float, str)):
        return json.dumps(value, allow_nan=False, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_json_with_decimal_numbers(item) for item in value) + "]"
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("JSON object keys must be strings")
        return "{" + ",".join(
            json.dumps(key, ensure_ascii=False) + ":" + _json_with_decimal_numbers(item)
            for key, item in value.items()
        ) + "}"
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")
