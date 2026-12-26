"""Internal fact records, kept distinct from raw inputs and extraction drafts.

Support flags are set by the review/validation boundary, never inferred from
schema validity or excerpt occurrence. These are not public write DTOs.
"""

from datetime import date
from typing import Generic, Literal, TypeVar
from uuid import UUID

from pydantic import ConfigDict, Field, StrictBool, model_validator

from app.schemas.common import (
    AwareTime, Concept, Count, Currency, Money, NonNegativeCount, NonNegativeNumber,
    Schema, validate_money,
)
from app.schemas.trip import Coordinates

T = TypeVar("T")
Source = Literal["apify_import", "pasted_text", "fixture", "user_edit"]


class Provenance(Schema):
    source: Source | None = None
    input_id: UUID | None = None
    evidence_text: str | None = Field(default=None, min_length=1, max_length=2000)
    json_pointer: str | None = None
    confirmed_by_user: bool = False
    support_validated: bool = False
    edited_at: AwareTime | None = None
    prior_snapshot_revision: NonNegativeCount | None = None
    explanation: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_provenance(self) -> "Provenance":
        if self.source == "user_edit":
            if self.edited_at is None or self.prior_snapshot_revision is None:
                raise ValueError("user edits need edit time and prior snapshot revision (0 for first review)")
        if self.evidence_text is not None and self.input_id is None:
            raise ValueError("evidence must refer to an immutable input")
        if self.json_pointer is not None and not self.json_pointer.startswith("/"):
            raise ValueError("JSON pointer must start with /")
        return self

    @property
    def supported(self) -> bool:
        if self.source == "user_edit":
            return True
        # A review can explicitly confirm a sourced assertion without rewriting
        # its provenance. Bare evidence and validation flags alone prove nothing.
        return self.source is not None and (
            self.confirmed_by_user or (
                self.support_validated and self.input_id is not None
                and self.evidence_text is not None
                and (self.source != "apify_import" or self.json_pointer is not None)
            )
        )


class Fact(Provenance, Generic[T]):
    value: T | None = None
    state: Literal["known", "unknown", "conditional", "conflicting"] = "unknown"
    conditions: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_state(self) -> "Fact[T]":
        if self.state in {"unknown", "conflicting"} and self.value is not None:
            raise ValueError("unknown/conflicting scalar values must be null")
        if self.state == "known" and self.value is None:
            raise ValueError("known facts need a value")
        if self.state == "conditional" and not (self.conditions or "").strip():
            raise ValueError("conditional facts need nonblank conditions")
        if self.state == "known" and self.conditions is not None:
            raise ValueError("conditions must remain conditional until resolved")
        return self

    @property
    def usable(self) -> bool:
        return self.state == "known" and self.supported


class AmenityObservation(Provenance):
    state: Literal["present", "absent", "unknown", "conditional", "conflicting"] = "unknown"
    conditions: str | None = Field(default=None, max_length=2000)
    source_wording: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def validate_state(self) -> "AmenityObservation":
        if self.state == "conditional" and not (self.conditions or "").strip():
            raise ValueError("conditional amenities need nonblank conditions")
        if self.state in {"present", "absent"} and self.conditions is not None:
            raise ValueError("unresolved conditions cannot become present/absent")
        return self


class Quote(Schema):
    check_in: Fact[date] = Field(default_factory=Fact[date])
    check_out: Fact[date] = Field(default_factory=Fact[date])
    guests: Fact[Count] = Field(default_factory=Fact[Count])
    pets: Fact[NonNegativeCount] = Field(default_factory=Fact[NonNegativeCount])
    total: Fact[Money] = Field(default_factory=Fact[Money])
    nightly_rate: Fact[Money] = Field(default_factory=Fact[Money])
    currency: Fact[Currency] = Field(default_factory=Fact[Currency])
    fee_completeness: Fact[Literal["complete", "incomplete", "unknown"]] = Field(default_factory=Fact)
    pet_fee_applicability: Fact[Literal["included", "excluded", "not_applicable", "unknown"]] = Field(default_factory=Fact)

    @model_validator(mode="after")
    def validate_quote(self) -> "Quote":
        if self.check_in.state == self.check_out.state == "known":
            if self.check_out.value <= self.check_in.value:
                raise ValueError("quote check_out must be after check_in")
        currency = self.currency.value if self.currency.state == "known" else None
        for money in (self.total, self.nightly_rate):
            if money.value is not None:
                validate_money(money.value, currency)
        return self


class PetPolicy(Schema):
    allowed: Fact[StrictBool] = Field(default_factory=Fact[StrictBool])
    max_count: Fact[NonNegativeCount] = Field(default_factory=Fact[NonNegativeCount])
    # Known empty text means an explicit assertion of no restrictions.
    restrictions: Fact[str] = Field(default_factory=Fact[str])
    fee: Fact[Money] = Field(default_factory=Fact[Money])
    fee_currency: Fact[Currency] = Field(default_factory=Fact[Currency])

    @model_validator(mode="after")
    def validate_fee(self) -> "PetPolicy":
        if self.fee.value is not None:
            validate_money(self.fee.value, self.fee_currency.value)
        return self


class ListingFacts(Schema):
    title: Fact[str] = Field(default_factory=Fact[str])
    max_humans: Fact[Count] = Field(default_factory=Fact[Count])
    bedrooms: Fact[NonNegativeCount] = Field(default_factory=Fact[NonNegativeCount])
    beds: Fact[NonNegativeCount] = Field(default_factory=Fact[NonNegativeCount])
    sleeping_arrangements: list[Fact[str]] = Field(default_factory=list, max_length=500)
    quote: Quote = Field(default_factory=Quote)
    pets: PetPolicy = Field(default_factory=PetPolicy)
    amenities: dict[Concept, AmenityObservation] = Field(default_factory=dict, max_length=500)
    amenity_completeness: Fact[Literal["complete", "incomplete", "unknown"]] = Field(default_factory=Fact)
    cancellation: Fact[str] = Field(default_factory=Fact[str])
    location_label: Fact[str] = Field(default_factory=Fact[str])
    coordinates: Fact[Coordinates] = Field(default_factory=Fact[Coordinates])


class ListingInput(Schema):
    """Immutable input representation; imported text contains retained excerpts only."""

    model_config = ConfigDict(frozen=True)

    input_id: UUID
    revision: Count
    source: Literal["pasted_text", "fixture", "apify_import"]
    text: str = Field(min_length=1, max_length=100000)
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    captured_at: AwareTime


class ExtractionDraft(Schema):
    input_id: UUID
    input_revision: Count
    model_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    facts: ListingFacts


class ListingSnapshot(ListingFacts):
    input_id: UUID | None = None
    input_revision: Count = 1
    reviewed_input_revision: Count | None = None
    snapshot_revision: Count = 1
    review_state: Literal["not_ready", "required", "complete", "stale"] = "required"

    @property
    def current_review(self) -> bool:
        return self.review_state == "complete" and self.reviewed_input_revision == self.input_revision


class RouteEstimate(Schema):
    """Route estimate bound to reviewed coordinates; its precision is preserved for display."""

    state: Literal["not_requested", "available", "unavailable", "stale"] = "not_requested"
    minutes: NonNegativeNumber | None = None
    km: NonNegativeNumber | None = None
    origin: Coordinates | None = None
    destination: Coordinates | None = None
    profile: Literal["driving"] = "driving"
    is_estimate: Literal[True] = True
    traffic_adjusted: Literal[False] = False
    provider: str | None = Field(default=None, min_length=1)
    retrieved_at: AwareTime | None = None

    @model_validator(mode="after")
    def available_metadata(self) -> "RouteEstimate":
        if self.state == "available" and any(value is None for value in (
            self.minutes, self.km, self.origin, self.destination, self.provider, self.retrieved_at,
        )):
            raise ValueError("available routes need estimates, dependency coordinates, provider and time")
        return self
