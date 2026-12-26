"""Review, amenity preferences and deterministic comparison routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.trips import ERROR_RESPONSES, LISTING_PATH
from app.schemas.common import Schema
from app.schemas.comparison import ComparisonResult
from app.schemas.review import (
    PreferencesView, PreferenceSuggestionRequest, PreferenceSuggestionView, ReviewRequest, ReviewView,
)
from app.schemas.shortlist import AmenitySelection
from app.services.review import ReviewService


class CompareRequest(Schema):
    """Comparison always uses saved requirements and facts."""


def get_service(request: Request) -> ReviewService:
    return request.app.state.review


Service = Annotated[ReviewService, Depends(get_service)]
router = APIRouter(prefix="/api/v1/trips", tags=["review"], responses=ERROR_RESPONSES)
FACTS_PATH = LISTING_PATH + "/facts"
PREFERENCES_PATH = "/{trip_id}/preferences"


@router.get(FACTS_PATH, response_model=ReviewView)
def read_facts(trip_id: UUID, listing_id: UUID, service: Service):
    return service.read_facts(trip_id, listing_id)


@router.patch(FACTS_PATH, response_model=ReviewView)
def save_facts(trip_id: UUID, listing_id: UUID, request: ReviewRequest, service: Service):
    return service.save_facts(trip_id, listing_id, request)


@router.get(PREFERENCES_PATH, response_model=PreferencesView)
def read_preferences(trip_id: UUID, service: Service):
    return service.read_preferences(trip_id)


@router.put(PREFERENCES_PATH, response_model=PreferencesView)
def save_preferences(trip_id: UUID, request: AmenitySelection, service: Service):
    return service.save_preferences(trip_id, request)


@router.post(PREFERENCES_PATH + "/parse", response_model=PreferenceSuggestionView)
def parse_preferences(trip_id: UUID, request: PreferenceSuggestionRequest, service: Service):
    return service.parse_preferences(trip_id, request)


@router.post("/{trip_id}/compare", response_model=ComparisonResult)
def compare(trip_id: UUID, service: Service, request: CompareRequest | None = None):
    return service.compare(trip_id)
