"""Explicit review choices and read views for the saved shortlist."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StrictBool, StrictInt, field_validator, model_validator

from app.schemas.common import AwareTime, Concept, Count, Schema
from app.schemas.listing import ListingSnapshot
from app.schemas.trip import Coordinates

ReviewState = Literal["not_ready", "required", "complete", "stale"]
FactPath = Annotated[str, Field(min_length=1, max_length=225)]
FactText = Annotated[str, Field(max_length=2000)]


class ReviewEdit(Schema):
    state: Literal["known", "present", "absent", "unknown", "conditional", "conflicting"]
    value: FactText | StrictInt | StrictBool | Coordinates | None = None
    conditions: FactText | None = None
    source_wording: FactText | None = None
    evidence_text: FactText | None = None
    explanation: str | None = Field(default=None, max_length=4000)

    @field_validator("value", "conditions", "source_wording", "evidence_text", "explanation")
    @classmethod
    def validate_text_encoding(cls, value):
        if isinstance(value, str):
            value.encode("utf-8")
        return value

    @model_validator(mode="after")
    def validate_edit(self) -> "ReviewEdit":
        if self.state != "conditional" and self.conditions is not None:
            raise ValueError("only conditional observations can carry conditions")
        if self.evidence_text is not None and not self.evidence_text.strip():
            raise ValueError("evidence cannot be blank")
        if self.source_wording is not None and not self.source_wording.strip():
            raise ValueError("amenity wording cannot be blank")
        return self


class ReviewRequest(Schema):
    expected_revision: Count
    expected_input_revision: Count
    draft_attempt_id: UUID | None = None
    confirm_paths: list[FactPath] = Field(default_factory=list, max_length=1025)
    edits: dict[FactPath, ReviewEdit] = Field(default_factory=dict, max_length=1025)

    @model_validator(mode="after")
    def validate_choices(self) -> "ReviewRequest":
        paths = set(self.confirm_paths)
        if len(paths) != len(self.confirm_paths):
            raise ValueError("each path can be confirmed only once")
        if paths.intersection(self.edits):
            raise ValueError("choose either confirmation or correction for a fact")
        return self


class ReviewView(Schema):
    revision: Count
    listing_id: UUID
    input_id: UUID | None
    input_revision: Count | None
    review_state: ReviewState
    snapshot: ListingSnapshot | None
    reviewed_at: AwareTime | None
    draft_attempt_id: UUID | None


class AmenityOption(Schema):
    id: Concept
    label: str


class PreferencesView(Schema):
    revision: Count
    union_revision: Count
    review_complete: bool
    amenities: list[AmenityOption]
    valued_amenities: list[Concept]
    missing_selected_amenities: list[Concept]
    optional_preferences_text: str


class PreferenceSuggestionRequest(Schema):
    expected_revision: Count
    union_revision: Count
    text: str = Field(min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def validate_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("preference text cannot be blank")
        value.encode("utf-8")
        return value


class PreferenceSuggestionFailure(Schema):
    code: str
    message: str
    recovery: list[str]


class PreferenceSuggestionView(Schema):
    revision: Count
    union_revision: Count
    confirmed: Literal[False] = False
    suggested_amenities: list[Concept]
    failure: PreferenceSuggestionFailure | None
