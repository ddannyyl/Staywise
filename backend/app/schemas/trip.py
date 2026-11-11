from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TripCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")  # pydantic setting that rejects
    # fields the model doesn't define
    check_in: date
    check_out: date
    guests: int = Field(gt=0)
    budget_total: Decimal | None = Field(
        default=None, ge=0, max_digits=12, decimal_places=2)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    required_amenities: list[str] = Field(default_factory=list)
    minimum_separate_beds: int | None = Field(default=None, gt=0)
    minimum_private_bedrooms: int | None = Field(default=None, gt=0)
    requires_pet_friendly: bool

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError(
                "currency must be a three-letter code, such as USD or CAD")
        return normalized

    @field_validator("required_amenities")
    @classmethod
    def normalize_amenities(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for value in values:
            amenity = value.strip()
            if not amenity:
                raise ValueError("required amenity names cannot be blank")
            key = amenity.casefold()
            if key not in seen:
                normalized.append(amenity)
                seen.add(key)
        return normalized

    @model_validator(mode="after")
    def validate_trip_requirements(self) -> "TripCreate":
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        if self.budget_total is not None and self.currency is None:
            raise ValueError(
                "currency is required when budget_total is provided")
        return self
