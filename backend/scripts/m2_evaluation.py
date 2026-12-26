"""Run the authored, offline deterministic M2 scoring evaluation.

This measures the rule engine against reviewed synthetic facts. It does not run
or measure listing extraction, Gemini, Apify, or live routing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
MANIFEST = ROOT / "data" / "fixtures" / "m2-evaluation" / "cases.json"
sys.path.insert(0, str(BACKEND))

from app.domain.constraints import compare_listing, compare_listings  # noqa: E402
from app.domain.scoring import displayed_score  # noqa: E402
from app.schemas.listing import (  # noqa: E402
    AmenityObservation, Fact, ListingSnapshot, PetPolicy, Quote, RouteEstimate,
)
from app.schemas.trip import Coordinates, Destination, TripCreate  # noqa: E402

EVALUATOR_VERSION = "m2-deterministic-1"
FIXED_TIME = datetime(2027, 1, 1, tzinfo=timezone.utc)
FIXED_INPUT = UUID("20000000-0000-4000-8000-000000000001")
FIXED_DESTINATION = Coordinates(latitude="43.5", longitude="-80.6", precision="exact")


def _known(value: Any) -> dict[str, Any]:
    if value is None:
        return {"state": "unknown"}
    return {
        "value": value,
        "state": "known",
        "source": "user_edit",
        "edited_at": FIXED_TIME,
        "prior_snapshot_revision": 0,
    }


def _observation(state: str) -> dict[str, Any]:
    return {
        "state": state,
        "source": "user_edit",
        "edited_at": FIXED_TIME,
        "prior_snapshot_revision": 0,
    }


def _build_case(case: dict[str, Any], manifest: dict[str, Any]) -> tuple[TripCreate, ListingSnapshot, RouteEstimate | None]:
    trip_data = case["trip"]
    destination = Destination.model_validate(case.get("destination", manifest["destination"]))
    trip = TripCreate(
        check_in=date(2027, 3, 10), check_out=date(2027, 3, 14), guests=4,
        pets=trip_data.get("pets", 0), total_budget=trip_data["total_budget"], currency="CAD",
        min_bedrooms=2, min_beds=3, valued_amenities=trip_data.get("valued_amenities", []),
        target_destination=destination, target_driving_minutes=trip_data["target_driving_minutes"],
    )
    facts = case["facts"]
    quote = Quote(
        check_in=_known(date(2027, 3, 10)), check_out=_known(date(2027, 3, 14)),
        guests=_known(4), pets=_known(trip_data.get("pets", 0)),
        total=_known(Decimal(facts["total"]) if facts.get("total") is not None else None),
        currency=_known("CAD"),
        fee_completeness=_known("complete" if facts.get("total") is not None else None),
        pet_fee_applicability=_known("not_applicable" if trip_data.get("pets", 0) == 0 else None),
    )
    raw_coordinates = facts.get("coordinates")
    coordinate_fact = _known(Coordinates.model_validate(raw_coordinates)) if raw_coordinates else {"state": "unknown"}
    pets = PetPolicy(allowed=_known(facts["pets_allowed"])) if "pets_allowed" in facts else PetPolicy()
    amenities = {
        name: AmenityObservation(**_observation(state))
        for name, state in facts.get("amenities", {}).items()
    }
    snapshot = ListingSnapshot(
        input_id=FIXED_INPUT, input_revision=1, reviewed_input_revision=1,
        snapshot_revision=1, review_state="complete",
        max_humans=Fact[int](**_known(4)), beds=Fact[int](**_known(3)),
        bedrooms=Fact[int](**_known(2)), quote=quote, pets=pets, amenities=amenities,
        amenity_completeness=Fact[str](**_known("complete" if amenities else None)),
        coordinates=Fact[Coordinates](**coordinate_fact),
    )
    route_data = case.get("route")
    route = None
    if route_data is not None:
        route = RouteEstimate(
            state=route_data["state"], minutes=route_data.get("minutes"), km=route_data.get("km"),
            origin=Coordinates.model_validate(route_data["origin"]),
            destination=Coordinates.model_validate(route_data["destination"]),
            provider="synthetic-offline", retrieved_at=FIXED_TIME,
        )
    return trip, snapshot, route


def _actual(case_id: str, trip: TripCreate, snapshot: ListingSnapshot, route: RouteEstimate | None) -> dict[str, Any]:
    result = compare_listing(1, trip, snapshot, route=route)
    components = {}
    for name, component in result.components.items():
        components[name] = {
            "status": component.status,
            "weight": str(component.weight),
            "value": str(displayed_score(component.value)) if component.value is not None else None,
        }
    return {
        "eligibility": result.eligibility,
        "components": components,
        "overall": str(result.overall) if result.overall is not None else None,
        "reason_codes": sorted({reason.code for reason in result.reasons}),
    }


def _compare_expected(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if actual["eligibility"] != expected["eligibility"]:
        errors.append("eligibility")
    if actual["overall"] != expected.get("overall"):
        errors.append("overall")
    for name, expected_component in expected["components"].items():
        actual_component = actual["components"].get(name)
        if actual_component is None:
            errors.append(f"components.{name}.missing")
            continue
        for field in ("status", "value", "weight"):
            if field in expected_component and actual_component[field] != expected_component[field]:
                errors.append(f"components.{name}.{field}")
    if not set(expected.get("reason_codes_include", [])).issubset(actual["reason_codes"]):
        errors.append("reason_codes_include")
    return errors


def _invariance_checks(cases: list[dict[str, Any]], built: dict[str, tuple[TripCreate, ListingSnapshot, RouteEstimate | None]]) -> dict[str, Any]:
    case = cases[0]
    trip, snapshot, route = built[case["id"]]
    first_id, second_id = 101, 102
    original = compare_listing(first_id, trip, snapshot, route=route)
    forward = compare_listings(1, trip, {first_id: snapshot, second_id: snapshot}, routes={first_id: route, second_id: route})
    reverse = compare_listings(1, trip, {second_id: snapshot, first_id: snapshot}, routes={first_id: route, second_id: route})
    by_id_forward = {str(item.listing_id): item.model_dump(mode="json", exclude={"recommendation"}) for item in forward.listings}
    by_id_reverse = {str(item.listing_id): item.model_dump(mode="json", exclude={"recommendation"}) for item in reverse.listings}
    pair_order_invariant = by_id_forward == by_id_reverse and set(map(str, forward.leader_ids)) == set(map(str, reverse.leader_ids))
    tie_behavior = (
        set(map(str, forward.leader_ids)) == {str(first_id), str(second_id)}
        and all(item.recommendation == "co_leader" for item in forward.listings)
    )

    worse_quote = quote_with_total(snapshot.quote, Decimal("2000.00"))
    worse_snapshot = snapshot.model_copy(update={"quote": worse_quote})
    expanded = compare_listings(1, trip, {first_id: snapshot, second_id: worse_snapshot},
                                routes={first_id: route, second_id: route})
    first_expanded = next(item for item in expanded.listings if item.listing_id == first_id)
    candidate_addition_invariant = first_expanded.overall == original.overall
    return {
        "pair_order": {"passed": pair_order_invariant, "cases": 1},
        "candidate_addition": {"passed": candidate_addition_invariant, "cases": 1},
        "ties": {"passed": tie_behavior, "co_leaders": sorted(map(str, forward.leader_ids)), "cases": 1},
        "checks_passed": sum((pair_order_invariant, candidate_addition_invariant, tie_behavior)),
        "checks_total": 3,
    }


def quote_with_total(quote: Quote, total: Decimal) -> Quote:
    total_fact = Fact[Decimal](**_known(total))
    return quote.model_copy(update={"total": total_fact})


def evaluate(manifest_path: Path = MANIFEST) -> dict[str, Any]:
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw.decode("utf-8"))
    cases = manifest["cases"]
    if not 5 <= len(cases) <= 10:
        raise ValueError("M2 evaluation needs 5 to 10 labeled synthetic cases")
    case_ids = [case["id"] for case in cases]
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("M2 case IDs must be unique")

    built = {case["id"]: _build_case(case, manifest) for case in cases}
    records = []
    decision_correct = component_status_correct = component_status_total = 0
    component_value_correct = component_value_total = overall_visibility_correct = 0
    overall_score_correct = overall_score_total = reason_expectations_correct = 0
    repeatability_correct = 0
    for case in cases:
        trip, snapshot, route = built[case["id"]]
        actual = _actual(case["id"], trip, snapshot, route)
        repeated = _actual(case["id"], trip, snapshot, route)
        repeatable = actual == repeated
        repeatability_correct += int(repeatable)
        expected = case["expected"]
        mismatches = _compare_expected(expected, actual)
        decision_ok = actual["eligibility"] == expected["eligibility"]
        decision_correct += int(decision_ok)
        for name, expected_component in expected["components"].items():
            actual_component = actual["components"].get(name, {})
            component_status_total += 1
            component_status_correct += int(actual_component.get("status") == expected_component["status"])
            if expected_component.get("status") == "known":
                component_value_total += 1
                component_value_correct += int(actual_component.get("value") == expected_component.get("value"))
        overall_expected = expected.get("overall") is not None
        overall_visibility_correct += int((actual["overall"] is not None) == overall_expected)
        if overall_expected:
            overall_score_total += 1
            overall_score_correct += int(actual["overall"] == expected["overall"])
        reason_codes_ok = set(expected.get("reason_codes_include", [])).issubset(actual["reason_codes"])
        reason_expectations_correct += int(reason_codes_ok)
        records.append({
            "id": case["id"],
            "source_text_sha256": hashlib.sha256(case["source_text"].encode("utf-8")).hexdigest(),
            "expected": expected,
            "actual": actual,
            "repeatable": repeatable,
            "mismatches": mismatches,
        })

    invariance = _invariance_checks(cases, built)
    all_checks_passed = (
        all(not record["mismatches"] and record["repeatable"] for record in records)
        and invariance["checks_passed"] == invariance["checks_total"]
    )
    return {
        "evaluation_version": EVALUATOR_VERSION,
        "suite_version": manifest["suite_version"],
        "dataset_kind": "synthetic reviewed facts; deterministic engine only",
        "extraction_quality_measured": False,
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "cases": {"count": len(records), "passed": sum(not item["mismatches"] for item in records), "records": records},
        "metrics": {
            "eligibility": {"correct": decision_correct, "total": len(records)},
            "component_status": {"correct": component_status_correct, "total": component_status_total},
            "known_component_values": {"correct": component_value_correct, "total": component_value_total},
            "overall_visibility": {"correct": overall_visibility_correct, "total": len(records)},
            "known_overall_scores": {"correct": overall_score_correct, "total": overall_score_total},
            "reason_expectations": {"correct": reason_expectations_correct, "total": len(records)},
            "repeatability": {"identical": repeatability_correct, "total": len(records)},
            "invariance": invariance,
        },
        "all_checks_passed": all_checks_passed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--output", type=Path, help="write machine-readable JSON to this path instead of stdout")
    args = parser.parse_args(argv)
    result = evaluate(args.manifest)
    serialized = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(serialized, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(serialized)
    return 0 if result["all_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
