"""Explicit, bounded geocoding and route-estimate API."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.api.errors import ErrorResponse
from app.schemas.routing import (
    DestinationCandidates, DestinationCandidateRequest, RouteEstimatesRequest, RouteEstimatesResult,
)
from app.services.routes import RouteService


def get_service(request: Request) -> RouteService:
    return request.app.state.routes


Service = Annotated[RouteService, Depends(get_service)]
router = APIRouter(
    prefix="/api/v1/trips", tags=["routes"],
    responses={
        404: {"model": ErrorResponse, "description": "Trip or listing not found"},
        409: {"model": ErrorResponse, "description": "Stale revision or route basis"},
        413: {"model": ErrorResponse, "description": "Request exceeds 1 MiB"},
        422: {"model": ErrorResponse, "description": "Invalid fields"},
        503: {"model": ErrorResponse, "description": "Destination provider unavailable"},
    },
)


@router.post("/{trip_id}/destination-candidates", response_model=DestinationCandidates)
def destination_candidates(trip_id: UUID, request: DestinationCandidateRequest, service: Service):
    return service.destination_candidates(trip_id, request)


@router.post("/{trip_id}/route-estimates", response_model=RouteEstimatesResult)
def estimate_routes(trip_id: UUID, request: RouteEstimatesRequest, service: Service):
    return service.estimate(trip_id, request)
