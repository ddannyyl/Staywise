"""Validated requirements; all guests are humans (adults for Actor requests)."""

from datetime import date
from decimal import Decimal

from pydantic import Field, field_validator, model_validator

from app.schemas.common import (
    Concept, Count, Currency, Money, NonNegativeCount, PositiveNumber, Schema,
    validate_money,
)


class Coordinates(Schema):
    latitude: Decimal = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: Decimal = Field(ge=-180, le=180, allow_inf_nan=False)
    precision: str = Field(pattern="^(exact|approximate|unknown)$")


class Destination(Schema):
    label: str = Field(min_length=1, max_length=500)
    coordinates: Coordinates | None = None
    confirmed_by_user: bool = False

    @field_validator("label")
    @classmethod
    def nonblank_label(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("destination label cannot be blank")
        return value.strip()


class TripCreate(Schema):
    check_in: date
    check_out: date
    guests: Count
    pets: NonNegativeCount = 0
    total_budget: Money = Field(gt=0)
    currency: Currency = "CAD"
    min_bedrooms: NonNegativeCount = 0
    min_beds: NonNegativeCount = 0
    valued_amenities: list[Concept] = Field(default_factory=list, max_length=5000)
    target_destination: Destination | None = None
    target_driving_minutes: PositiveNumber | None = None
    optional_preferences_text: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def validate_requirements(self) -> "TripCreate":
        if self.check_out <= self.check_in:
            raise ValueError("check_out must be after check_in")
        validate_money(self.total_budget, self.currency)
        if len(set(self.valued_amenities)) != len(self.valued_amenities):
            raise ValueError("valued amenities must be unique canonical concepts")
        return self
