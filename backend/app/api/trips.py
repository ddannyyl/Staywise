"""HTTP request and response models for the P04 workflow."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from pydantic import Field, ValidationError, field_validator

from app.api.errors import ErrorResponse
from app.schemas.common import Concept, Count, Currency, Money, NonNegativeCount, PositiveNumber, Schema
from app.schemas.listing import ListingFacts, ListingInput
from app.schemas.review import ReviewState
from app.schemas.shortlist import ShortlistReplace
from app.schemas.trip import Destination, TripCreate
from app.services.shortlist import ShortlistService


class RevisionRequest(Schema):
    expected_revision: Count


class TripPatch(RevisionRequest):
    check_in: date | None = None
    check_out: date | None = None
    guests: Count | None = None
    pets: NonNegativeCount | None = None
    total_budget: Money | None = None
    currency: Currency | None = None
    min_bedrooms: NonNegativeCount | None = None
    min_beds: NonNegativeCount | None = None
    valued_amenities: list[Concept] | None = Field(default=None, max_length=5000)
    target_destination: Destination | None = None
    target_driving_minutes: PositiveNumber | None = None
    optional_preferences_text: str | None = Field(default=None, max_length=4000)


class TextRequest(RevisionRequest):
    text: str = Field(min_length=1, max_length=100000)

    @field_validator("text")
    @classmethod
    def validate_text(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("pasted text cannot be blank")
        text.encode("utf-8")
        return text


class ImportFailure(Schema):
    code: str
    message: str
    recovery: list[str]


class EntryView(Schema):
    listing_id: UUID
    room_id: str
    original_url: str
    canonical_url: str
    import_state: Literal["not_requested", "running", "succeeded", "manual_input_required", "failed"]
    input_state: Literal["none", "saved"]
    input_id: UUID | None
    input_revision: int | None
    input_source: Literal["pasted_text", "apify_import", "fixture"] | None
    extraction_state: Literal["not_requested", "running", "succeeded", "failed", "blocked"]
    review_state: ReviewState
    import_attempt_id: UUID | None = None
    import_started_at: datetime | None = None
    import_finished_at: datetime | None = None
    provider_build_id: str | None = None
    remote_cleanup_state: Literal["not_applicable", "pending", "deleted", "failed"]
    failure: ImportFailure | None = None


class TripView(Schema):
    trip_id: UUID
    revision: int
    requirements: TripCreate
    shortlist_state: Literal["not_set", "saved"]
    entries: list[EntryView]


class InputView(ListingInput):
    import_attempt_id: UUID | None = None
    provider_build_id: str | None = None


class ListingDetail(Schema):
    revision: int
    entry: EntryView
    input: InputView | None
    imported_facts: ListingFacts | None


class DeletedTrip(Schema):
    trip_id: UUID
    deleted: Literal[True]
    remote_cleanup_incomplete: bool


def get_service(request: Request) -> ShortlistService:
    return request.app.state.shortlist


Service = Annotated[ShortlistService, Depends(get_service)]
ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "Malformed JSON"},
    404: {"model": ErrorResponse, "description": "Trip or listing not found"},
    409: {"model": ErrorResponse, "description": "Stale revision, active import, or unresolved previous run"},
    413: {"model": ErrorResponse, "description": "Request exceeds 1 MiB"},
    422: {"model": ErrorResponse, "description": "Invalid fields"},
}
router = APIRouter(prefix="/api/v1/trips", tags=["trips"], responses=ERROR_RESPONSES)
LISTING_PATH = "/{trip_id}/listings/{listing_id}"


@router.post("", response_model=TripView, status_code=201)
def create_trip(requirements: TripCreate, service: Service):
    return service.create_trip(requirements)


@router.get("/{trip_id}", response_model=TripView)
def get_trip(trip_id: UUID, service: Service):
    return service.read_trip(trip_id)


@router.patch("/{trip_id}", response_model=TripView)
def patch_trip(trip_id: UUID, request: TripPatch, service: Service):
    changes = request.model_dump(mode="json", exclude_unset=True, exclude={"expected_revision"})
    try:
        return service.patch_trip(trip_id, request.expected_revision, changes)
    except ValidationError as error:
        raise RequestValidationError(error.errors()) from None


@router.delete("/{trip_id}", response_model=DeletedTrip)
def delete_trip(trip_id: UUID, expected_revision: Annotated[int, Query(ge=1, le=2147483647)], service: Service):
    return service.delete_trip(trip_id, expected_revision)


@router.put("/{trip_id}/shortlist", response_model=TripView)
def replace_shortlist(trip_id: UUID, request: ShortlistReplace, service: Service):
    return service.replace_shortlist(trip_id, request)


@router.get(LISTING_PATH, response_model=ListingDetail)
def get_listing(trip_id: UUID, listing_id: UUID, service: Service):
    return service.read_listing(trip_id, listing_id)


@router.post(LISTING_PATH + "/text", response_model=ListingDetail, status_code=201)
def save_text(trip_id: UUID, listing_id: UUID, request: TextRequest, service: Service):
    return service.save_text(trip_id, listing_id, request.expected_revision, request.text)


@router.post(LISTING_PATH + "/import", response_model=ListingDetail)
def import_listing(trip_id: UUID, listing_id: UUID, request: RevisionRequest, service: Service):
    return service.import_listing(trip_id, listing_id, request.expected_revision)
