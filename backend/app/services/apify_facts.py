"""Project a single matching Actor row into retained evidence and review candidates."""

import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from uuid import UUID, uuid4

from pydantic import ValidationError

from app.schemas.common import Count, Money, NonNegativeCount, validate_money
from app.schemas.listing import AmenityObservation, Fact, ListingFacts, ListingInput, Quote
from app.schemas.shortlist import ListingURL
from app.services.apify import ImportProblem, as_object, nonnegative_number
from app.schemas.trip import Coordinates


@dataclass(frozen=True)
class NormalizedImport:
    source: ListingInput
    facts: ListingFacts


class Evidence:
    def __init__(self, input_id: UUID):
        self.input_id = input_id
        self.lines: list[str] = []

    def retain(self, pointer: str, value) -> dict:
        # The retained source uses a stable projection of the original scalar.
        # Decimal values are serialized directly to avoid binary float rounding.
        encoded = str(value) if isinstance(value, Decimal) else json.dumps(value, ensure_ascii=False)
        excerpt = f"{pointer}\t{encoded}"
        if len(excerpt) > 2000:
            raise ImportProblem("PROVIDER_OUTPUT_TOO_LARGE")
        self.lines.append(excerpt)
        return {
            "source": "apify_import", "input_id": self.input_id,
            "evidence_text": excerpt, "json_pointer": pointer,
        }

    def source(self, revision: int) -> ListingInput:
        text = "\n".join(self.lines)
        if len(text) > 100000:
            raise ImportProblem("PROVIDER_OUTPUT_TOO_LARGE")
        try:
            digest = sha256(text.encode("utf-8")).hexdigest()
        except UnicodeEncodeError:
            raise ImportProblem("PROVIDER_OUTPUT_INVALID") from None
        return ListingInput(
            input_id=self.input_id, revision=revision, source="apify_import", text=text,
            sha256=digest, captured_at=datetime.now(timezone.utc),
        )


def normalize_import(output: object, room_id: str, input_revision: int) -> NormalizedImport:
    if not isinstance(output, list) or len(output) != 1 or not isinstance(output[0], dict):
        raise ImportProblem("PROVIDER_OUTPUT_INVALID")
    row = output[0]
    if not matching_identity(row, room_id):
        raise ImportProblem("PROVIDER_OUTPUT_INVALID")

    evidence = Evidence(uuid4())
    facts = ListingFacts()
    for attribute, key in (("title", "title"), ("location_label", "locationLabel")):
        text = row.get(key)
        if isinstance(text, str) and text.strip():
            setattr(facts, attribute, Fact[str](value=text, state="known", **evidence.retain(f"/{key}", text)))
    for attribute, key, count_type, minimum in (
        ("max_humans", "personCapacity", Count, 1),
        ("bedrooms", "bedrooms", NonNegativeCount, 0),
        ("beds", "beds", NonNegativeCount, 0),
    ):
        value = row.get(key)
        if type(value) is int and minimum <= value <= 2147483647:
            setattr(facts, attribute, Fact[count_type](value=value, state="known", **evidence.retain(f"/{key}", value)))
    facts.quote = normalize_price(as_object(row.get("price")), evidence)
    facts.amenities = amenity_candidates(row.get("amenityList"), evidence)
    facts.coordinates = normalize_coordinates(row.get("coordinates"), evidence)
    if not evidence.lines:
        raise ImportProblem("PROVIDER_OUTPUT_INVALID")
    return NormalizedImport(evidence.source(input_revision), facts)


def normalize_coordinates(value: object, evidence: Evidence) -> Fact[Coordinates]:
    """Retain only explicitly supplied coordinates; never infer precision from digits."""
    raw = value
    precision = "approximate"
    if isinstance(value, dict):
        lat = value.get("latitude", value.get("lat"))
        lon = value.get("longitude", value.get("lng"))
        supplied_precision = value.get("precision")
        if supplied_precision in {"exact", "approximate", "unknown"}:
            precision = supplied_precision
    elif isinstance(value, (list, tuple)) and len(value) == 2:
        lat, lon = value
    elif isinstance(value, str):
        pieces = re.fullmatch(r"\s*(-?(?:\d+(?:\.\d*)?|\.\d+))\s*,\s*(-?(?:\d+(?:\.\d*)?|\.\d+))\s*", value)
        if pieces is None:
            return Fact[Coordinates]()
        lat, lon = pieces.groups()
    else:
        return Fact[Coordinates]()
    latitude, longitude = nonnegative_or_signed_number(lat), nonnegative_or_signed_number(lon)
    if latitude is None or longitude is None:
        return Fact[Coordinates]()
    try:
        coordinates = Coordinates(latitude=latitude, longitude=longitude, precision=precision)
    except ValidationError:
        return Fact[Coordinates]()
    return Fact[Coordinates](
        value=coordinates, state="known", **evidence.retain("/coordinates", raw),
    )


def nonnegative_or_signed_number(value: object) -> Decimal | None:
    if type(value) not in (int, float, Decimal, str):
        return None
    try:
        number = Decimal(str(value))
    except (ValueError, InvalidOperation):
        return None
    return number if number.is_finite() else None


def matching_identity(row: dict, room_id: str) -> bool:
    raw_id = row.get("id")
    if type(raw_id) not in (int, str) or str(raw_id) != room_id:
        return False
    if row.get("url") is None:
        return True
    try:
        return ListingURL(original_url=row["url"]).room_id == room_id
    except ValidationError:
        return False


def price_date(value: object) -> date | None:
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def normalize_price(price: dict, evidence: Evidence) -> Quote:
    quote = Quote()
    check_in = price_date(price.get("checkIn"))
    check_out = price_date(price.get("checkOut"))
    if check_in is None or check_out is None or check_in < check_out:
        if check_in is not None:
            quote.check_in = Fact[date](
                value=check_in, state="known", **evidence.retain("/price/checkIn", price["checkIn"]),
            )
        if check_out is not None:
            quote.check_out = Fact[date](
                value=check_out, state="known", **evidence.retain("/price/checkOut", price["checkOut"]),
            )
    for attribute, key in (("total", "total"), ("nightly_rate", "perNight")):
        value = nonnegative_number(price.get(key))
        if value is None:
            continue
        try:
            validate_money(value, None)
        except ValueError:
            continue
        setattr(quote, attribute, Fact[Money](value=value, state="known", **evidence.retain(f"/price/{key}", price[key])))
    return quote


def amenity_candidates(items: object, evidence: Evidence) -> dict[str, AmenityObservation]:
    if not isinstance(items, list):
        return {}
    if len(items) > 500:
        raise ImportProblem("PROVIDER_OUTPUT_TOO_LARGE")
    candidates: dict[str, AmenityObservation] = {}
    for index, wording in enumerate(items):
        if not isinstance(wording, str) or not wording.strip():
            continue
        label = unicodedata.normalize("NFKC", wording).strip().casefold()
        concept = "-".join(re.findall(r"[^\W_]+", label))
        if concept == "wi-fi":
            concept = "wifi"
        if not concept or len(concept) > 200 or concept in candidates:
            continue
        # Flat labels are advertised candidates. Wording with conditions or
        # negation needs interpretation before assigning a presence state.
        plain = re.fullmatch(r"[\w -]+", label) and not re.search(r"\b(no|not|paid|only|unavailable|optional)\b", label)
        candidates[concept] = AmenityObservation(
            state="present" if plain else "unknown", source_wording=wording,
            **evidence.retain(f"/amenityList/{index}", wording),
        )
    return candidates
