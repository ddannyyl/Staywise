"""Explicit P03-label to runtime DTO projection for comparison smoke checks.

This is test glue only: the authored fixture envelope is not an API payload.
Fields without a lossless supported runtime mapping are deliberately omitted.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.schemas.listing import ListingFacts
from app.services.extraction_facts import normalize_amenity


def _fact(record):
    if not isinstance(record, dict):
        return {"state": "unknown", "value": None}
    return {key: value for key, value in record.items() if key in {
        "state", "value", "conditions", "source", "input_id", "evidence_text", "confirmed_by_user",
    }}


def project_expected_payload(path: Path) -> dict:
    envelope = json.loads(path.read_text(encoding="utf-8"))
    source = envelope["reviewed_snapshot"]["facts"]
    projected = {}
    for key in ("title", "max_humans", "bedrooms", "beds"):
        projected[key] = _fact(source[key])

    quote_source = source["quote"]
    quote_keys = ("check_in", "check_out", "guests", "pets", "total", "nightly_rate", "currency",
                  "fee_completeness", "pet_fee_applicability")
    projected["quote"] = {key: _fact(quote_source[key]) for key in quote_keys}

    pet_source = source["pets"]
    policy = _fact(pet_source["policy"])
    if policy.get("value") is not None:
        policy["value"] = policy["value"] == "allowed"
    restrictions = _fact(pet_source["restrictions"])
    if isinstance(restrictions.get("value"), list):
        restrictions["value"] = "; ".join(restrictions["value"])
    projected["pets"] = {
        "allowed": policy,
        "max_count": _fact(pet_source["max_count"]),
        "restrictions": restrictions,
        "fee": _fact(pet_source["fee_amount"]),
        "fee_currency": _fact(pet_source["fee_currency"]),
    }

    projected["amenity_completeness"] = _fact(source["amenity_list_completeness"])
    projected["amenities"] = _source_amenities(path, envelope)
    cancellation = source.get("cancellation", {})
    projected["cancellation"] = _fact(cancellation.get("summary", {"state": "unknown", "value": None}))
    location = source.get("location", {})
    projected["location_label"] = _fact(location.get("label", {"state": "unknown", "value": None}))
    return projected


def project_expected_facts(path: Path) -> ListingFacts:
    return ListingFacts.model_validate(project_expected_payload(path))


def _source_amenities(path: Path, envelope: dict) -> dict:
    """Project lexical amenity wording from raw text, never from fixture aliases."""
    text = (path.parent / envelope["input"]["file"]).read_text(encoding="utf-8")
    input_id = envelope["input"]["input_id"]
    output = {}

    def add(wording: str, line: str, state: str, conditions: str | None = None):
        concept = normalize_amenity(wording)
        output[concept] = {
            "state": state, "conditions": conditions, "source_wording": wording,
            "source": "fixture", "input_id": input_id, "evidence_text": line,
            "confirmed_by_user": True,
        }

    for line in text.splitlines():
        if "advertised amenity list:" in line:
            listing = line.split("advertised amenity list:", 1)[1].strip().rstrip(".")
            for phrase in listing.split(";"):
                wording = phrase.strip()
                if wording:
                    add(wording, line, "present")
            continue
        absence = re.fullmatch(r"No ([A-Za-z0-9 -]+)\.", line.strip())
        if absence:
            wording = absence.group(1).strip()
            add(wording, line, "absent")
            continue
        conditional = re.fullmatch(r"One (.+?) space is available only with (.+?)\.", line.strip())
        if conditional:
            add(conditional.group(1).strip(), line, "conditional", conditional.group(2).strip())
    return output


def _fact_paths(value, prefix="") -> set[str]:
    if isinstance(value, dict):
        if "state" in value and "value" in value:
            return {prefix}
        result = set()
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else key
            result.update(_fact_paths(child, path))
        return result
    return set()


def unmapped_fixture_fact_paths(path: Path) -> set[str]:
    """Derive fixture fact paths with no direct mapping in this test adapter."""
    envelope = json.loads(path.read_text(encoding="utf-8"))
    facts = envelope["reviewed_snapshot"]["facts"]
    source_paths = _fact_paths(facts)
    mapped_paths = {
        "title", "max_humans", "bedrooms", "beds",
        "quote.check_in", "quote.check_out", "quote.guests", "quote.pets", "quote.total",
        "quote.nightly_rate", "quote.currency", "quote.fee_completeness", "quote.pet_fee_applicability",
        "pets.policy", "pets.max_count", "pets.restrictions", "pets.fee_amount", "pets.fee_currency",
        "amenity_list_completeness", "cancellation.summary", "location.label",
    }
    runtime_amenities = _source_amenities(path, envelope)
    mapped_paths.update(f"amenities.{key}" for key in runtime_amenities)
    return source_paths - mapped_paths
