"""Deterministic comparison rules for reviewed trip and listing data."""

from app.schemas.comparison import (
    ComparisonCheck,
    ListingComparison,
)
from app.schemas.listing import ListingSnapshot
from app.schemas.trip import TripCreate


def compare_listing(
    listing_id: int, trip: TripCreate, listing: ListingSnapshot
) -> ListingComparison:
    """Evaluate one listing against trip requirements without external effects."""
    checks: list[ComparisonCheck] = []
    questions: list[str] = []

    # Capacity is independent of the quote's guest count.
    if listing.max_guests is None:
        checks.append(ComparisonCheck(
            code="capacity", status="unknown",
            message="Maximum guest capacity is not known.",
            evidence=listing.field_evidence.get("max_guests"),
        ))
        questions.append("Confirm the listing's maximum guest capacity.")
    elif listing.max_guests < trip.guests:
        checks.append(ComparisonCheck(
            code="capacity", status="fail",
            message=f"The listing accommodates {listing.max_guests}, fewer than the {trip.guests} guests on this trip.",
            evidence=listing.field_evidence.get("max_guests"),
        ))
    else:
        checks.append(ComparisonCheck(
            code="capacity", status="pass",
            message=f"The listing accommodates {listing.max_guests}; the trip has {trip.guests} guests.",
            evidence=listing.field_evidence.get("max_guests"),
        ))

    quote = listing.quote
    quote_mismatches: list[str] = []
    if quote is None:
        quote_mismatches.append("no quote was provided")
    else:
        if quote.check_in is None:
            quote_mismatches.append("quote check-in date is missing")
        elif quote.check_in != trip.check_in:
            quote_mismatches.append("quote check-in date does not match")
        if quote.check_out is None:
            quote_mismatches.append("quote check-out date is missing")
        elif quote.check_out != trip.check_out:
            quote_mismatches.append("quote check-out date does not match")
        if quote.guests is None:
            quote_mismatches.append("quote guest count is missing")
        elif quote.guests != trip.guests:
            quote_mismatches.append("quote guest count does not match")
        if trip.currency is None:
            quote_mismatches.append("trip currency is not set")
        elif quote.currency is None:
            quote_mismatches.append("quote currency is missing")
        elif quote.currency != trip.currency:
            quote_mismatches.append("quote currency does not match")
        if quote.total is None:
            quote_mismatches.append("quote total is missing")

    quote_evidence = listing.field_evidence.get("quote")
    comparable = quote is not None and not quote_mismatches
    if comparable:
        checks.append(ComparisonCheck(
            code="quote_comparability", status="pass",
            message="The quote matches the trip dates, guest count, and currency.",
            evidence=quote_evidence,
        ))
        comparable_total = quote.total
    else:
        checks.append(ComparisonCheck(
            code="quote_comparability", status="unknown",
            message="The quote cannot be compared: " + "; ".join(quote_mismatches) + ".",
            evidence=quote_evidence,
        ))
        questions.append("Confirm a total quote for the trip dates, guest count, and currency.")
        comparable_total = None

    if trip.budget_total is None:
        checks.append(ComparisonCheck(
            code="budget", status="pass", message="No trip budget limit was set."
        ))
    elif not comparable:
        checks.append(ComparisonCheck(
            code="budget", status="unknown",
            message="Budget fit cannot be checked until the quote matches the trip.",
            evidence=quote_evidence,
        ))
        questions.append("Verify a comparable total before checking it against the budget.")
    elif quote.total > trip.budget_total:
        checks.append(ComparisonCheck(
            code="budget", status="fail",
            message=f"The comparable total {quote.total} {trip.currency} exceeds the budget of {trip.budget_total} {trip.currency}.",
            evidence=quote_evidence,
        ))
    else:
        checks.append(ComparisonCheck(
            code="budget", status="pass",
            message=f"The comparable total {quote.total} {trip.currency} is within the budget of {trip.budget_total} {trip.currency}.",
            evidence=quote_evidence,
        ))

    amenity_lookup = {key.casefold(): value for key, value in listing.amenities.items()}
    for required in trip.required_amenities:
        observation = amenity_lookup.get(required.casefold())
        code = "amenity:" + required.casefold().replace(" ", "_")
        if observation is None or observation.state == "unknown":
            checks.append(ComparisonCheck(
                code=code, status="unknown",
                message=f"Whether the required amenity {required} is available is not known.",
                evidence=observation.evidence_excerpt if observation else None,
            ))
            questions.append(f"Confirm whether {required} is available for this stay.")
        elif observation.state == "absent":
            checks.append(ComparisonCheck(
                code=code, status="fail",
                message=f"The required amenity {required} is explicitly absent.",
                evidence=observation.evidence_excerpt,
            ))
        elif observation.state == "conditional":
            condition = f" Condition: {observation.conditions}." if observation.conditions else ""
            checks.append(ComparisonCheck(
                code=code, status="unknown",
                message=f"The required amenity {required} is conditional and is not confirmed for this stay.{condition}",
                evidence=observation.evidence_excerpt,
            ))
            questions.append(f"Confirm whether the condition for {required} will be met during this stay.")
        else:
            checks.append(ComparisonCheck(
                code=code, status="pass",
                message=f"The required amenity {required} is listed as present.",
                evidence=observation.evidence_excerpt,
            ))

    if trip.requires_pet_friendly:
        pet_policy = listing.pets_allowed
        if pet_policy.state == "absent":
            checks.append(ComparisonCheck(
                code="pet_friendly", status="fail",
                message="The listing explicitly does not allow pets.",
                evidence=pet_policy.evidence_excerpt,
            ))
        elif pet_policy.state == "present":
            checks.append(ComparisonCheck(
                code="pet_friendly", status="pass",
                message="The listing says pets are allowed.",
                evidence=pet_policy.evidence_excerpt,
            ))
        else:
            condition = f" Condition: {pet_policy.conditions}." if pet_policy.conditions else ""
            message = (
                "The listing's pet policy is conditional and needs confirmation."
                if pet_policy.state == "conditional"
                else "The listing's pet policy is not known."
            )
            checks.append(ComparisonCheck(
                code="pet_friendly", status="unknown",
                message=message + condition,
                evidence=pet_policy.evidence_excerpt,
            ))
            questions.append("Confirm that the listing allows your pet for this stay.")

    for field, requirement, label in (
        ("separate_beds", trip.minimum_separate_beds, "separate beds"),
        ("bedrooms", trip.minimum_private_bedrooms, "private bedrooms"),
    ):
        if requirement is None:
            continue
        observed = getattr(listing, field)
        if observed is None:
            checks.append(ComparisonCheck(
                code=field, status="unknown",
                message=f"The number of {label} is not known.",
                evidence=listing.field_evidence.get(field),
            ))
            questions.append(f"Confirm the number of {label}.")
        elif observed < requirement:
            checks.append(ComparisonCheck(
                code=field, status="fail",
                message=f"The listing has {observed} {label}; at least {requirement} are required.",
                evidence=listing.field_evidence.get(field),
            ))
        else:
            checks.append(ComparisonCheck(
                code=field, status="pass",
                message=f"The listing has {observed} {label}; at least {requirement} are required.",
                evidence=listing.field_evidence.get(field),
            ))

    if any(check.status == "fail" for check in checks):
        status = "ineligible"
    elif any(check.status == "unknown" for check in checks):
        status = "needs_verification"
    else:
        status = "eligible"

    return ListingComparison(
        listing_id=listing_id,
        status=status,
        checks=checks,
        comparable_total=comparable_total,
        verification_questions=list(dict.fromkeys(questions)),
    )
