from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


PositiveInt = Annotated[int, Field(gt=0)]
NonNegativeInt = Annotated[int, Field(ge=0)]


AmenityState = Literal["present", "absent", "conditional", "unknown"]


class AmenityObservation(BaseModel):
    """An observed amenity state, with optional context and supporting text."""

    model_config = ConfigDict(extra="forbid")

    state: AmenityState = "unknown"
    conditions: str | None = None
    evidence_excerpt: str | None = None
    evidence_validated: bool = False
    user_confirmed: bool = False


class Quote(BaseModel):
    """A listing price quote tied to its own dates, guest count, and currency."""

    model_config = ConfigDict(extra="forbid")

    check_in: date | None = None
    check_out: date | None = None
    guests: PositiveInt | None = None
    total: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("currency must be a three-letter code, such as USD or CAD")
        return normalized

    @model_validator(mode="after")
    def validate_quote_dates(self) -> "Quote":
        if (
            self.check_in is not None
            and self.check_out is not None
            and self.check_out <= self.check_in
        ):
            raise ValueError("quote check_out must be after quote check_in")
        return self


class ListingSnapshot(BaseModel):
    """Listing facts presented for review or saved after user confirmation."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    source_url: AnyHttpUrl | None = None
    max_guests: PositiveInt | None = None
    quote: Quote | None = None
    bedrooms: NonNegativeInt | None = None
    separate_beds: NonNegativeInt | None = None
    pets_allowed: AmenityObservation = Field(default_factory=AmenityObservation)
    sleeping_spaces: list[str] = Field(default_factory=list)
    amenities: dict[str, AmenityObservation] = Field(default_factory=dict)
    # Excerpts are keyed by fact name, such as "max_guests" or "bedrooms".
    # Evidence checking belongs in the extraction service, not this schema.
    field_evidence: dict[str, str] = Field(default_factory=dict)
    user_reviewed: bool = False

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("sleeping_spaces")
    @classmethod
    def normalize_sleeping_spaces(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value for value in normalized):
            raise ValueError("sleeping space descriptions cannot be blank")
        return normalized

    @field_validator("amenities")
    @classmethod
    def normalize_amenity_keys(
        cls, values: dict[str, AmenityObservation]
    ) -> dict[str, AmenityObservation]:
        normalized: dict[str, AmenityObservation] = {}
        for key, observation in values.items():
            amenity = key.strip()
            if not amenity:
                raise ValueError("amenity names cannot be blank")
            normalized[amenity] = observation
        return normalized
