"""Bounded and injectable client for the selected Apify Actor."""

import http.client
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, DecimalException
from typing import Protocol
from urllib.parse import urlencode

from app.schemas.trip import TripCreate


ACTOR = "data_wiki~airbnb-scraper"
RUN_COST_LIMIT = Decimal("0.01")
RESPONSE_LIMIT = 2 * 1024 * 1024
ACTIVE_STATUSES = {"READY", "RUNNING", "TIMING-OUT", "ABORTING"}
DATASET_FIELDS = "id,url,title,personCapacity,bedrooms,beds,amenityList,price,locationLabel,coordinates"


class ImportProblem(Exception):
    def __init__(self, code: str):
        self.code = code


class ApifyHTTPError(Exception):
    def __init__(self, status: int, error_type: str | None = None):
        self.status = status
        self.error_type = error_type


class ApifyTransport(Protocol):
    def request(self, method: str, path: str, *, query: dict | None = None, payload: dict | None = None) -> object:
        """Call one Apify API path and return decoded JSON, or None for 204."""


def as_object(value: object) -> dict:
    return value if isinstance(value, dict) else {}


class HTTPSApifyTransport:
    """Only connects to the Apify API and neither follows redirects nor uses proxies."""

    def __init__(self, token: str):
        self._token = token

    def request(self, method: str, path: str, *, query: dict | None = None, payload: dict | None = None) -> object:
        conn = http.client.HTTPSConnection("api.apify.com", timeout=30 if method != "DELETE" else 5)
        if query:
            path = f"{path}?{urlencode(query)}"
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")
        try:
            conn.request(method, path, body, headers)
            with conn.getresponse() as response:
                if response.status == 204:
                    return None
                # Don't buffer unbounded error bodies either.
                raw = response.read(RESPONSE_LIMIT + 1)
                status = response.status
        except (OSError, ValueError, http.client.HTTPException):
            raise ImportProblem("PROVIDER_UNAVAILABLE") from None
        finally:
            conn.close()
        if len(raw) > RESPONSE_LIMIT:
            raise ImportProblem("PROVIDER_OUTPUT_TOO_LARGE")
        try:
            decoded = json.loads(raw, parse_float=Decimal)
        except (ValueError, RecursionError, OverflowError, DecimalException):
            if not 200 <= status < 300:
                raise ApifyHTTPError(status) from None
            raise ImportProblem("PROVIDER_OUTPUT_INVALID") from None
        if not 200 <= status < 300:
            error_type = as_object(as_object(decoded).get("error")).get("type")
            raise ApifyHTTPError(status, error_type if isinstance(error_type, str) else None)
        return decoded


def provider_id(value: object) -> str | None:
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value) else None


def nonnegative_number(value: object) -> Decimal | None:
    if type(value) not in (int, Decimal):
        return None
    amount = Decimal(value)
    return amount if amount.is_finite() and amount >= 0 else None


def quote_context(trip: TripCreate) -> dict:
    return {
        "checkIn": trip.check_in.isoformat(), "checkOut": trip.check_out.isoformat(),
        "adults": trip.guests, "pets": trip.pets, "currency": trip.currency,
    }


@dataclass(frozen=True)
class RemoteRun:
    run_id: str
    build_id: str | None
    status: str


FREE_LIMIT_ERRORS = {
    "limit-reached", "monthly-usage-limit-too-low", "not-enough-usage-to-run-paid-actor",
    "apify-plan-required-to-use-paid-actor", "max-total-charge-usd-below-minimum",
}


class ApifyImporter:
    def __init__(self, transport: ApifyTransport | None, *, free_import_enabled: bool = False):
        self.transport = transport
        self.free_import_enabled = free_import_enabled

    def _request(self, method: str, path: str, *, query: dict | None = None, payload: dict | None = None) -> object:
        if self.transport is None:
            raise ImportProblem("APIFY_NOT_CONFIGURED")
        return self.transport.request(method, path, query=query, payload=payload)

    def _verify_allowance(self) -> None:
        # Apify only permits pay-as-you-go on paid plans. Verify the account
        # hard stop as well as headroom before making a chargeable request.
        account = as_object(as_object(self._request("GET", "/v2/users/me")).get("data"))
        plan = as_object(account.get("plan"))
        credits = nonnegative_number(plan.get("monthlyUsageCreditsUsd"))
        if (
            plan.get("tier") != "FREE" or nonnegative_number(plan.get("monthlyBasePriceUsd")) != 0
            or account.get("isPaying") is not False or credits is None
            or account.get("organizationOwnerUserId") is not None
        ):
            raise ImportProblem("APIFY_FREE_USAGE_UNVERIFIED")
        limits = as_object(as_object(self._request("GET", "/v2/users/me/limits")).get("data"))
        maximum = nonnegative_number(as_object(limits.get("limits")).get("maxMonthlyUsageUsd"))
        usage = nonnegative_number(as_object(limits.get("current")).get("monthlyUsageUsd"))
        if maximum is None or usage is None or maximum > credits:
            raise ImportProblem("APIFY_FREE_USAGE_UNVERIFIED")
        if usage >= maximum or maximum - usage < RUN_COST_LIMIT:
            raise ImportProblem("APIFY_FREE_LIMIT")

    def start(self, room_id: str, context: dict) -> RemoteRun:
        if self.transport is None:
            raise ImportProblem("APIFY_NOT_CONFIGURED")
        if not self.free_import_enabled:
            # Operator enables this after disabling run sharing, setting run
            # access to Restricted and creating a restricted account token.
            raise ImportProblem("APIFY_FREE_USAGE_UNVERIFIED")
        if context["adults"] > 16 or context["pets"] > 10 or context["checkIn"] < date.today().isoformat():
            raise ImportProblem("IMPORT_CONTEXT_UNRESOLVED")
        try:
            self._verify_allowance()
        except ApifyHTTPError as error:
            if error.status in (401, 403):
                raise ImportProblem("APIFY_FREE_USAGE_UNVERIFIED") from None
            raise map_http_error(error) from None

        payload = {
            **context, "urls": [f"https://www.airbnb.com/rooms/{room_id}"], "maxItems": 1,
            "children": 0, "infants": 0, "includeDetails": True, "includeCalendar": False,
            "includeReviews": False, "proxyConfiguration": {"useApifyProxy": False},
        }
        query = {
            "waitForFinish": 20, "timeout": 30, "maxTotalChargeUsd": str(RUN_COST_LIMIT),
            "restartOnError": "false", "forcePermissionLevel": "LIMITED_PERMISSIONS",
        }
        try:
            response = self._request("POST", f"/v2/actors/{ACTOR}/runs", query=query, payload=payload)
        except ApifyHTTPError as error:
            if error.status >= 500:
                raise ImportProblem("PROVIDER_OUTCOME_UNKNOWN") from None
            raise map_http_error(error) from None
        except ImportProblem:
            # A timeout or malformed success response could still have started a run.
            raise ImportProblem("PROVIDER_OUTCOME_UNKNOWN") from None
        run = as_object(as_object(response).get("data"))
        run_id = provider_id(run.get("id"))
        if run_id is None:
            raise ImportProblem("PROVIDER_OUTCOME_UNKNOWN")
        status = run.get("status")
        return RemoteRun(run_id, provider_id(run.get("buildId")), status if isinstance(status, str) else "")

    def fetch_result(self, run: RemoteRun) -> object:
        path = f"/v2/actor-runs/{run.run_id}"
        state = run.status
        try:
            if state in ACTIVE_STATUSES:
                response = self._request("GET", path, query={"waitForFinish": 15})
                state = as_object(as_object(response).get("data")).get("status")
            if state == "SUCCEEDED":
                query = {"limit": 2, "fields": DATASET_FIELDS, "format": "json"}
                return self._request("GET", f"{path}/dataset/items", query=query)
            if not isinstance(state, str) or state in ACTIVE_STATUSES or not state:
                raise ImportProblem("PROVIDER_OUTCOME_UNKNOWN")
            raise ImportProblem("PROVIDER_UNAVAILABLE")
        except ApifyHTTPError as error:
            raise map_http_error(error) from None

    def cleanup(self, run_id: str) -> bool:
        path = f"/v2/actor-runs/{run_id}"
        try:
            response = self._request("GET", path)
        except (ApifyHTTPError, ImportProblem):
            return False
        run = as_object(as_object(response).get("data"))
        if run.get("status") not in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            return False

        deleted = True
        for storage in ("dataset", "key-value-store", "request-queue"):
            deleted = self._delete(f"{path}/{storage}") and deleted
        # Extra storage may be shared with other runs. Keep the run and its
        # reference for console cleanup when ownership cannot be established.
        return deleted and only_default_run_storage(run) and self._delete(path)

    def _delete(self, path: str) -> bool:
        try:
            self._request("DELETE", path)
        except ApifyHTTPError as error:
            return error.status == 404
        except ImportProblem:
            return False
        return True


def only_default_run_storage(run: dict) -> bool:
    defaults = {
        "datasets": "defaultDatasetId",
        "keyValueStores": "defaultKeyValueStoreId",
        "requestQueues": "defaultRequestQueueId",
    }
    aliases = {}
    for collection, field in defaults.items():
        default_id = provider_id(run.get(field))
        if default_id is None:
            return False
        aliases[collection] = {"default": default_id}
    return run.get("storageIds") == aliases


def map_http_error(error: ApifyHTTPError) -> ImportProblem:
    if error.status == 402 or error.error_type in FREE_LIMIT_ERRORS:
        return ImportProblem("APIFY_FREE_LIMIT")
    if error.status in (401, 403):
        return ImportProblem("APIFY_ACCESS_DENIED")
    if error.status == 429:
        return ImportProblem("APIFY_RATE_LIMIT")
    return ImportProblem("PROVIDER_UNAVAILABLE")
