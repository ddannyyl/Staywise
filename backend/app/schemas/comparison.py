"""Deterministic comparison output; unknown component values remain null."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.schemas.common import Count, Currency, NonNegativeCount, Schema
from app.schemas.listing import Provenance, RouteEstimate

EntityID = Count | UUID
EligibilityStatus = Literal["eligible", "needs_verification", "ineligible"]


class ComparisonCheck(Schema):
    code: str = Field(min_length=1)
    severity: Literal["confirmed", "failure", "unknown", "warning"]
    fact_path: str
    message: str = Field(min_length=1)
    provenance: Provenance | None = None
    conditions: str | None = None


class QuotedTotal(Schema):
    amount: Decimal
    currency: Currency | None
    fact_status: Literal["supported", "unverified"]
    provenance: Provenance | None = None


class ScoreComponent(Schema):
    status: Literal["known", "unknown"]
    value: Decimal | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    weight: Decimal = Field(gt=0, le=1, allow_inf_nan=False)
    matched: NonNegativeCount | None = None
    unresolved: NonNegativeCount | None = None
    not_advertised: list[str] = Field(default_factory=list)
    basis: dict[str, str | int | Decimal | None] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_value(self) -> "ScoreComponent":
        if (self.status == "known") != (self.value is not None):
            raise ValueError("only known components have a value")
        return self


class ListingComparison(Schema):
    listing_id: EntityID
    original_url: str | None = None
    eligibility: EligibilityStatus
    snapshot_revision: Count | None
    price_comparable: bool
    quoted_total: QuotedTotal | None = None
    comparable_total: Decimal | None = None
    components: dict[Literal["amenities", "price", "driving"], ScoreComponent]
    overall: Decimal | None = Field(default=None, ge=0, le=100)
    recommendation: Literal["leader", "co_leader"] | None = None
    reasons: list[ComparisonCheck] = Field(default_factory=list)
    verification_questions: list[str] = Field(default_factory=list)
    route: RouteEstimate | None = None

    @model_validator(mode="after")
    def validate_score_visibility(self) -> "ListingComparison":
        if self.overall is not None and any(c.status == "unknown" for c in self.components.values()):
            raise ValueError("overall must be hidden when an applicable component is unknown")
        if self.recommendation is not None and (self.eligibility != "eligible" or self.overall is None):
            raise ValueError("only eligible entries with complete scores can be recommended")
        return self


class ComparisonResult(Schema):
    trip_id: EntityID
    basis_revision: Count
    rules_version: str = "p02-m1-v1"
    normalization_version: str = "canonical-ids-v1"
    listings: list[ListingComparison] = Field(min_length=2, max_length=10)
    leader_ids: list[EntityID] = Field(default_factory=list)
