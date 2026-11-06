from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


CheckStatus = Literal["pass", "fail", "unknown", "warning"]


EligibilityStatus = Literal["eligible", "needs_verification", "ineligible"]


class ComparisonCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1)
    status: CheckStatus
    message: str = Field(min_length=1)
    evidence: str | None = None


class ListingComparison(BaseModel):
    """The deterministic result for one saved listing snapshot."""

    model_config = ConfigDict(extra="forbid")

    listing_id: int = Field(gt=0)
    status: EligibilityStatus
    checks: list[ComparisonCheck] = Field(default_factory=list)
    comparable_total: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    relative_price: Decimal | None = Field(default=None, max_digits=12, decimal_places=2)
    verification_questions: list[str] = Field(default_factory=list)


class ComparisonResult(BaseModel):
    """Results for comparing two to five listings against one trip."""

    model_config = ConfigDict(extra="forbid")

    trip_id: int = Field(gt=0)
    listings: list[ListingComparison] = Field(min_length=2, max_length=5)
