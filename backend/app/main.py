from contextlib import asynccontextmanager
from os import getenv
from pathlib import Path

from dotenv import dotenv_values
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.errors import BodyLimitMiddleware, register_error_handlers
from app.api.extraction import router as extraction_router
from app.api.review import router as review_router
from app.api.routes import router as routes_router
from app.api.trips import router as trips_router
from app.db.sqlite import Database
from app.models.extraction import ExtractionAttemptRecord, ExtractionDraftRecord  # noqa: F401
from app.models.routes import RouteEstimateRecord  # noqa: F401
from app.services.apify import ApifyImporter, HTTPSApifyTransport
from app.services.extraction import ExtractionService
from app.services.gemini import GeminiExtractor
from app.services.review import ReviewService
from app.services.routes import RouteService
from app.services.routing import HTTPSHeiGITTransport, HeiGITRoutingProvider
from app.services.shortlist import ShortlistService


def create_app(
    database_path: str | Path | None = None, *, importer: ApifyImporter | None = None,
    extractor: GeminiExtractor | None = None, route_provider: HeiGITRoutingProvider | None = None,
) -> FastAPI:
    local = dotenv_values(Path(__file__).resolve().parents[1] / ".env", interpolate=False) if database_path is None else {}
    if database_path is None:
        local_db = Path(__file__).resolve().parents[2] / "staywise.db"
        database_path = getenv("STAYWISE_DB_PATH") or local_db
    database = Database(database_path)
    if importer is None:
        token = (getenv("APIFY_TOKEN", local.get("APIFY_TOKEN")) or "").strip()
        transport = HTTPSApifyTransport(token) if token else None
        importer = ApifyImporter(transport, free_import_enabled=getenv("APIFY_ENABLE_FREE_IMPORT", local.get("APIFY_ENABLE_FREE_IMPORT")) == "1")
    if extractor is None:
        extractor = GeminiExtractor.from_environment(local)
    if route_provider is None:
        enabled = getenv("HEIGIT_ENABLE_ROUTING", local.get("HEIGIT_ENABLE_ROUTING")) == "1"
        api_key = (getenv("HEIGIT_API_KEY", local.get("HEIGIT_API_KEY")) or "").strip()
        transport = HTTPSHeiGITTransport(api_key) if enabled and api_key else None
        disabled_code = "provider_disabled" if not enabled else "provider_not_configured"
        route_provider = HeiGITRoutingProvider(transport, disabled_code=disabled_code)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        database.initialize()
        try:
            yield
        finally:
            database.close()

    api = FastAPI(title="Staywise API", lifespan=lifespan)
    api.state.shortlist = ShortlistService(database, importer)
    api.state.extraction = ExtractionService(database, extractor)
    api.state.routes = RouteService(database, route_provider)
    api.state.review = ReviewService(database, extractor, api.state.routes)
    register_error_handlers(api)
    api.add_middleware(BodyLimitMiddleware)
    api.add_middleware(
        CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type"],
    )
    api.include_router(trips_router)
    api.include_router(extraction_router)
    api.include_router(review_router)
    api.include_router(routes_router)

    @api.get("/api/health")
    def health():
        return {"status": "ok"}

    return api


app = create_app()
