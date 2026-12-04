from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.api.admin import ADMIN_PATH, CATALOG_PATH, catalog_router, router as admin_router
from app.api.admin.reporting import router as reporting_router
from app.api.auth import AUTH_PATH, router as auth_router
from app.api.ai import AI_PATH, router as ai_router
from app.api.assistant import ASSISTANT_PATH, router as assistant_router
from app.api.dashboard import DASHBOARD_PATH, router as dashboard_router
from app.api.profile import PROFILE_PATH, router as profile_router
from app.api.trips import TRIPS_PATH, router as trips_router
from app.core.config import Settings
from app.core.logging import SystemCode, record_system_event
from app.db.session import create_database_engine


class LivenessResponse(BaseModel):
    status: Literal["ok"]


class ReadinessResponse(BaseModel):
    status: Literal["ready", "unavailable"]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    url = settings.sqlalchemy_url()
    engine = create_database_engine(url) if url is not None else None
    app.state.database_engine = engine
    app.state.session_factory = sessionmaker(engine) if engine is not None else None
    app.state.settings = settings
    try:
        yield
    finally:
        if engine is not None:
            engine.dispose()


app = FastAPI(title="AI Travel Planner API", version="0.1.0", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(reporting_router)
app.include_router(catalog_router)
app.include_router(ai_router)
app.include_router(assistant_router)
app.include_router(dashboard_router)
app.include_router(profile_router)
app.include_router(trips_router)


def is_trip_path(path: str) -> bool:
    return path == TRIPS_PATH or path.startswith(TRIPS_PATH + "/")


def is_assistant_path(path: str) -> bool:
    return path == ASSISTANT_PATH or path.startswith(ASSISTANT_PATH + "/")


@app.middleware("http")
async def prevent_private_response_caching(request: Request, call_next):
    path = request.url.path
    is_private = path.startswith((AUTH_PATH + "/", AI_PATH + "/")) or path.rstrip("/") in (PROFILE_PATH, DASHBOARD_PATH) or is_trip_path(path) or is_assistant_path(path) or path.startswith(ADMIN_PATH + "/") or path.rstrip("/") == CATALOG_PATH
    event_code = SystemCode.SERVICE_FAILURE
    try:
        response = await call_next(request)
    except SQLAlchemyError:
        if not is_private and not getattr(request.state, "private_response", False):
            raise
        event_code = SystemCode.DATABASE_UNAVAILABLE
        response = JSONResponse({"detail": "Database unavailable"}, status_code=503)
    except Exception:
        await store_system_event(request, 500, SystemCode.UNHANDLED_ERROR)
        raise
    if 500 <= response.status_code <= 599:
        await store_system_event(request, response.status_code, event_code)
    if is_private or getattr(request.state, "private_response", False) or "authorization" in request.headers:
        response.headers["Cache-Control"] = "no-store"
    return response


async def store_system_event(request: Request, status: int, code: SystemCode) -> None:
    route_template = getattr(request.scope.get("route"), "path", "")
    await run_in_threadpool(record_system_event, request.app.state.session_factory, route_template, status, code)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.startswith(AI_PATH + "/"):
        detail = "Invalid extraction input" if request.url.path.rstrip("/") == AI_PATH + "/extract" else "Invalid itinerary input"
        return JSONResponse({"detail": detail}, status_code=422)
    if request.url.path.startswith(AUTH_PATH + "/"):
        return JSONResponse({"detail": "Invalid authentication input"}, status_code=422)
    if request.url.path.rstrip("/") == PROFILE_PATH:
        return JSONResponse({"detail": "Invalid profile input"}, status_code=422)
    if is_trip_path(request.url.path):
        return JSONResponse({"detail": "Invalid trip input"}, status_code=422)
    if is_assistant_path(request.url.path):
        return JSONResponse({"detail": "Invalid conversation input"}, status_code=422)
    if request.url.path.startswith(ADMIN_PATH + "/") or request.url.path.rstrip("/") == CATALOG_PATH:
        return JSONResponse({"detail": "Invalid administration or catalog input"}, status_code=422)
    return await request_validation_exception_handler(request, exc)


@app.get("/health/live", tags=["Health"], summary="Check API liveness")
async def liveness() -> LivenessResponse:
    return LivenessResponse(status="ok")


@app.get(
    "/health/ready",
    tags=["Health"],
    summary="Check PostgreSQL connectivity",
    responses={503: {"model": ReadinessResponse, "description": "Database unavailable"}},
)
def readiness(request: Request, response: Response) -> ReadinessResponse:
    engine = request.app.state.database_engine
    if engine is not None:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1")).scalar_one()
            return ReadinessResponse(status="ready")
        except SQLAlchemyError:
            # Connection errors can contain internal connection details.
            pass
    response.status_code = 503
    return ReadinessResponse(status="unavailable")
