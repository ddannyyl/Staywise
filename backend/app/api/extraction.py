"""Explicit per-listing extraction and draft retrieval."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.api.trips import ERROR_RESPONSES, LISTING_PATH, RevisionRequest
from app.schemas.common import Count, Schema
from app.schemas.listing import ExtractionDraft
from app.services.extraction import ExtractionService


class ExtractionRequest(RevisionRequest):
    expected_input_revision: Count


class ExtractionFailure(Schema):
    code: str
    message: str
    recovery: list[str]


class ExtractionAttemptView(Schema):
    attempt_id: UUID
    started_at: datetime
    finished_at: datetime | None
    failure: ExtractionFailure | None


class ExtractionView(Schema):
    revision: Count
    listing_id: UUID
    input_id: UUID
    input_revision: Count
    is_current_input: bool
    extraction_state: Literal["not_requested", "running", "succeeded", "failed", "blocked"]
    attempt: ExtractionAttemptView | None
    draft_attempt_id: UUID | None
    draft: ExtractionDraft | None


def get_service(request: Request) -> ExtractionService:
    return request.app.state.extraction


Service = Annotated[ExtractionService, Depends(get_service)]
router = APIRouter(
    prefix="/api/v1/trips",
    tags=["extraction"],
    responses={
        **ERROR_RESPONSES,
        404: {**ERROR_RESPONSES[404], "description": "Trip, listing or input revision not found"},
        409: {**ERROR_RESPONSES[409], "description": "Stale revisions, unsupported input or active extraction"},
    },
)
EXTRACTION_PATH = LISTING_PATH + "/extract"


@router.post(EXTRACTION_PATH, response_model=ExtractionView)
def extract_pasted_input(trip_id: UUID, listing_id: UUID, request: ExtractionRequest, service: Service):
    return service.extract(trip_id, listing_id, request.expected_revision, request.expected_input_revision)


@router.get(EXTRACTION_PATH, response_model=ExtractionView)
def get_extraction(
    trip_id: UUID, listing_id: UUID, service: Service, input_revision: Annotated[int, Query(ge=1, le=2147483647)],
):
    return service.read(trip_id, listing_id, input_revision)
