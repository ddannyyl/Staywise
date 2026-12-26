"""Pure deterministic rules. No extraction, I/O, provider or persistence calls."""

from decimal import Decimal

from app.domain.scoring import displayed_score, driving_score, price_score
from app.schemas.comparison import (
    ComparisonCheck, ComparisonResult, EntityID, ListingComparison, QuotedTotal,
    ScoreComponent,
)
from app.schemas.listing import Fact, ListingSnapshot, Provenance, RouteEstimate
from app.schemas.trip import TripCreate


def compare_listing(
    listing_id: EntityID, trip: TripCreate, listing: ListingSnapshot,
    *, route: RouteEstimate | None = None, original_url: str | None = None,
) -> ListingComparison:
    """Consume internal reviewed records; provider request context is never evidence."""
    reasons: list[ComparisonCheck] = []
    questions: list[str] = []
    critical_unknown = False
    current = listing.current_review

    def usable(fact: Fact) -> bool:
        return current and fact.usable and (
            fact.input_id is None or fact.input_id == listing.input_id
        )

    def supported(provenance: Provenance) -> bool:
        return current and provenance.supported and (
            provenance.input_id is None or provenance.input_id == listing.input_id
        )

    def reason(code, severity, path, message, fact=None, *, critical=False, question=None):
        nonlocal critical_unknown
        reasons.append(ComparisonCheck(
            code=code, severity=severity, fact_path=path, message=message, provenance=fact,
            conditions=getattr(fact, "conditions", None) if fact is not None and supported(fact) else None,
        ))
        if critical and severity == "unknown":
            critical_unknown = True
        if question is not None:
            questions.append(question)

    if not current:
        reason("REVIEW_REQUIRED", "unknown", "review_state", "Current input has not been reviewed.",
               critical=True, question="Review the facts for the current listing input.")

    for path, minimum, failure_code in (
        ("max_humans", trip.guests, "HUMAN_CAPACITY_BELOW_REQUIRED"),
        ("beds", trip.min_beds, "BEDS_BELOW_REQUIRED"),
        ("bedrooms", trip.min_bedrooms, "BEDROOMS_BELOW_REQUIRED"),
    ):
        if minimum == 0:
            continue
        fact = getattr(listing, path)
        if not usable(fact):
            reason(path.upper() + "_UNKNOWN", "unknown", path,
                   f"{path} is unresolved for the required minimum of {minimum}.", fact,
                   critical=True, question=f"Confirm {path} for this stay.")
        elif fact.value < minimum:
            reason(failure_code, "failure", path,
                   f"{fact.value} is below the required {minimum}.", fact)
        else:
            reason(path.upper() + "_SATISFIED", "confirmed", path,
                   f"{fact.value} meets the required {minimum}.", fact)

    quote = listing.quote
    quote_ok = True
    for name, expected in (
        ("check_in", trip.check_in), ("check_out", trip.check_out),
        ("guests", trip.guests), ("currency", trip.currency), ("pets", trip.pets),
    ):
        fact = getattr(quote, name)
        if not usable(fact) or fact.value != expected:
            quote_ok = False
            suffix = "MISMATCH" if usable(fact) else "UNKNOWN"
            code_name = "HUMANS" if name == "guests" else name.upper()
            reason(f"QUOTE_{code_name}_{suffix}", "unknown", f"quote.{name}",
                   f"Captured quote {name} is unresolved or does not match {expected}.", fact,
                   critical=True, question=f"Confirm quote {name} for the current trip.")

    for name, allowed in (
        ("fee_completeness", {"complete"}),
        # not_applicable is valid even when pets are travelling: it means no
        # pet fee applies. It is distinct from an excluded or unknown fee.
        ("pet_fee_applicability", {"included", "not_applicable"}),
    ):
        fact = getattr(quote, name)
        if not usable(fact) or fact.value not in allowed:
            quote_ok = False
            reason("QUOTE_" + name.upper() + "_UNRESOLVED", "unknown", f"quote.{name}",
                   f"Quote {name} does not establish an all-fees trip total.", fact,
                   critical=True, question=f"Confirm quote {name}; unknown fees are not zero.")
    if not usable(quote.total):
        quote_ok = False
        reason("QUOTE_TOTAL_UNKNOWN", "unknown", "quote.total",
               "A supported whole-stay total is required; nightly rates are not extrapolated.", quote.total,
               critical=True, question="Confirm a whole-stay total including disclosed fees.")
    if quote_ok:
        reason("QUOTE_COMPARABLE", "confirmed", "quote.total",
               "The whole-stay quote matches dates, humans, currency, fees and pets.", quote.total)

    if trip.pets > 0:
        policy = listing.pets
        if usable(policy.allowed) and policy.allowed.value is False:
            reason("PETS_PROHIBITED", "failure", "pets.allowed", "Pets are explicitly prohibited.", policy.allowed)
        elif not usable(policy.allowed):
            reason("PET_ACCEPTANCE_UNKNOWN", "unknown", "pets.allowed", "Pet acceptance is unresolved.",
                   policy.allowed, critical=True, question="Confirm acceptance of the trip's pets.")
        max_count_stated = policy.max_count.state in {"known", "conditional", "conflicting"}
        if max_count_stated and not usable(policy.max_count):
            reason("PET_COUNT_UNKNOWN", "unknown", "pets.max_count", "The stated pet limit is unresolved.",
                   policy.max_count, critical=True, question="Confirm the host's stated pet limit.")
        elif usable(policy.max_count) and policy.max_count.value < trip.pets:
            reason("PET_COUNT_EXCEEDED", "failure", "pets.max_count",
                   f"The allowed count {policy.max_count.value} is below {trip.pets} pets.", policy.max_count)
        restrictions_stated = policy.restrictions.state in {"known", "conditional", "conflicting"}
        if restrictions_stated and (
            not usable(policy.restrictions) or policy.restrictions.state != "known"
            or policy.restrictions.value.strip()
        ):
            reason("PET_RESTRICTIONS_UNRESOLVED", "unknown", "pets.restrictions",
                   "Pet restrictions need confirmation for this trip.", policy.restrictions,
                   critical=True, question="Confirm whether the pet restrictions are satisfied.")
        # An included, supported whole-stay quote settles fee applicability;
        # do not add a separately captured pet fee a second time.

    count = len(trip.valued_amenities)
    weight = Decimal(1) / (3 if count else 2)
    components: dict[str, ScoreComponent] = {}
    if count:
        matched = unresolved = 0
        not_advertised: list[str] = []
        complete = usable(listing.amenity_completeness) and listing.amenity_completeness.value == "complete"
        for concept in sorted(trip.valued_amenities):
            observation = listing.amenities.get(concept)
            if observation is None and complete:
                not_advertised.append(concept)
                reason("AMENITY_NOT_ADVERTISED", "confirmed", f"amenities.{concept}",
                       f"{concept} is not advertised in the verified complete list.", listing.amenity_completeness)
            elif observation is not None and supported(observation) and observation.state in {"present", "absent"}:
                matched += observation.state == "present"
                reason("AMENITY_" + observation.state.upper(), "confirmed", f"amenities.{concept}",
                       f"{concept} is explicitly {observation.state}.", observation)
            else:
                unresolved += 1
                reason("AMENITY_UNKNOWN", "unknown", f"amenities.{concept}",
                       f"{concept} is unresolved.", observation, question=f"Is {concept} available for this stay?")
        components["amenities"] = ScoreComponent(
            status="unknown" if unresolved else "known",
            value=None if unresolved else Decimal(100) * matched / count,
            weight=weight, matched=matched, unresolved=unresolved,
            not_advertised=not_advertised, basis={"selected": count},
        )

    components["price"] = ScoreComponent(
        status="known" if quote_ok else "unknown",
        value=price_score(quote.total.value, trip.total_budget) if quote_ok else None,
        weight=weight,
        basis={"actual": quote.total.value if quote_ok else None, "target": trip.total_budget, "currency": trip.currency},
    )

    destination = trip.target_destination
    route_ok = (
        trip.target_driving_minutes is not None
        and destination is not None and destination.confirmed_by_user
        and destination.coordinates is not None and destination.coordinates.precision == "exact"
        and usable(listing.coordinates) and listing.coordinates.value.precision == "exact"
        and route is not None and route.state == "available"
        and route.origin == listing.coordinates.value and route.destination == destination.coordinates
    )
    components["driving"] = ScoreComponent(
        status="known" if route_ok else "unknown",
        value=driving_score(route.minutes, trip.target_driving_minutes) if route_ok else None,
        weight=weight,
        basis={"actual_minutes": route.minutes if route_ok else None,
               "target_minutes": trip.target_driving_minutes,
               "km": route.km if route_ok else None},
    )
    travel_requested = trip.target_driving_minutes is not None or destination is not None
    if not route_ok and travel_requested:
        reason("ROUTE_UNAVAILABLE", "unknown", "route",
               "Driving needs a configured target and a current estimate with usable confirmed coordinates.",
               question="Confirm destination, listing coordinates and a driving estimate.")

    failures = any(item.severity == "failure" for item in reasons)
    eligibility = "ineligible" if failures else "needs_verification" if critical_unknown else "eligible"
    overall = None
    if all(component.status == "known" for component in components.values()):
        # Equal arithmetic mean preserves the approved exact thirds/halves.
        overall = displayed_score(sum(c.value for c in components.values()) / len(components))
    quoted_total = None if quote.total.value is None else QuotedTotal(
        amount=quote.total.value,
        currency=quote.currency.value if quote.currency.value is not None else None,
        fact_status="supported" if usable(quote.total) else "unverified",
        provenance=quote.total,
    )
    return ListingComparison(
        listing_id=listing_id, original_url=original_url, eligibility=eligibility,
        snapshot_revision=listing.snapshot_revision, price_comparable=quote_ok,
        quoted_total=quoted_total, comparable_total=quote.total.value if quote_ok else None,
        components=components, overall=overall, reasons=reasons,
        verification_questions=list(dict.fromkeys(questions)), route=route,
    )


def compare_listings(
    trip_id: EntityID, trip: TripCreate, listings: dict[EntityID, ListingSnapshot],
    *, basis_revision: int = 1, routes: dict[EntityID, RouteEstimate] | None = None,
    original_urls: dict[EntityID, str] | None = None,
) -> ComparisonResult:
    """Keep every entry; eligible leaders tie at the displayed two-decimal score."""
    if not 2 <= len(listings) <= 10:
        raise ValueError("comparison requires 2 to 10 independent listings")
    results = [compare_listing(
        listing_id, trip, listing, route=(routes or {}).get(listing_id),
        original_url=(original_urls or {}).get(listing_id),
    ) for listing_id, listing in listings.items()]
    candidates = [item for item in results if item.eligibility == "eligible"]
    leaders = []
    # Unresolved candidates must not be silently discarded to create a winner.
    if candidates and not any(item.eligibility == "needs_verification" for item in results) and all(
        item.overall is not None for item in candidates
    ):
        best = max(item.overall for item in candidates)
        leaders = [item.listing_id for item in candidates if item.overall == best]
        for item in candidates:
            if item.listing_id in leaders:
                item.recommendation = "co_leader" if len(leaders) > 1 else "leader"
    return ComparisonResult(
        trip_id=trip_id, basis_revision=basis_revision, listings=results, leader_ids=leaders,
    )
