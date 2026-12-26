"""Transport-neutral destination lookup and route estimate DTOs."""

from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.schemas.common import AwareTime, Count, NonNegativeCount, NonNegativeNumber, Schema
from app.schemas.trip import Coordinates


class DestinationCandidateRequest(Schema):
    label: str = Field(min_length=1, max_length=500)

    @field_validator("label")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("destination label cannot be blank")
        return value.strip()


class DestinationCandidate(Schema):
    label: str = Field(min_length=1, max_length=500)
    coordinates: Coordinates


class CandidateIssue(Schema):
    index: NonNegativeCount
    code: Literal["invalid_candidate"]


class DestinationCandidates(Schema):
    candidates: list[DestinationCandidate] = Field(max_length=5)
    issues: list[CandidateIssue] = Field(max_length=20)


class RouteEstimatesRequest(Schema):
    expected_revision: Count
    listing_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=10)

    @model_validator(mode="after")
    def unique_ids(self) -> "RouteEstimatesRequest":
        if self.listing_ids is not None and len(set(self.listing_ids)) != len(self.listing_ids):
            raise ValueError("listing_ids must be unique")
        return self


class RouteEstimateOutcome(Schema):
    listing_id: UUID
    state: Literal["available", "unavailable"]
    minutes: NonNegativeNumber | None = None
    km: NonNegativeNumber | None = None
    precision: Literal["exact", "approximate", "unknown"] | None = None
    provider: str | None = None
    retrieved_at: AwareTime | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def state_matches_estimate(self) -> "RouteEstimateOutcome":
        if self.state == "available":
            if None in (self.minutes, self.km, self.precision, self.provider, self.retrieved_at):
                raise ValueError("available outcomes need a complete estimate")
        elif any(value is not None for value in (self.minutes, self.km, self.precision, self.provider, self.retrieved_at)):
            raise ValueError("unavailable outcomes cannot carry route values")
        return self


class RouteEstimatesResult(Schema):
    revision: Count
    outcomes: list[RouteEstimateOutcome] = Field(max_length=10)
