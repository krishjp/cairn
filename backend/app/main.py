from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DataError, SQLAlchemyError
from sqlmodel import Session
from app.api.v1.endpoints import (
    activities,
    admin,
    admin_closures,
    admin_reports,
    auth,
    moderation,
    photos,
    ranking,
    routes,
    strava,
    users,
)
from app.core.config import settings
from app.core.db import engine, get_session
from app.core.request_guard import NoStore, RequestGuard
from app.services.places import read_ahead
import logging

if not settings.is_development and settings.unsafe_settings():
    raise RuntimeError(
        "Refusing to start: "
        + "; ".join(settings.unsafe_settings())
        + ". For local development, set ENVIRONMENT=development."
    )

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s:     %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    read_ahead(engine)
    yield


# The API's description is only for people working on it
docs = {} if settings.is_development else {"openapi_url": None}
app = FastAPI(title=settings.PROJECT_NAME, lifespan=lifespan, **docs)

# Added before CORS, so that CORS wraps it and browsers can read its refusals
app.add_middleware(RequestGuard)
# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Added last, so that it also covers the refusals of the two above
app.add_middleware(NoStore)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    """
    Without the rejected values: echoing one such as NaN can't be written as JSON,
    which turned a 422 into a 500.
    """
    detail = [{k: e[k] for k in ("type", "loc", "msg")} for e in exc.errors()]
    return JSONResponse({"detail": detail}, 422)


@app.exception_handler(DataError)
async def unstorable_value(request: Request, exc: DataError):
    logger.warning(f"The database refused a value: {type(exc.orig).__name__}")
    return JSONResponse({"detail": "One of the values is out of range."}, 422)


@app.get("/health")
def health_check(session: Session = Depends(get_session)):
    try:
        session.exec(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse({"status": "database unavailable"}, 503)
    return {"status": "ok"}


app.include_router(
    strava.router, prefix=f"{settings.API_V1_STR}/strava", tags=["strava"]
)
app.include_router(admin.router, prefix=f"{settings.API_V1_STR}/admin", tags=["admin"])
app.include_router(
    admin_closures.router, prefix=f"{settings.API_V1_STR}/admin", tags=["admin"]
)
app.include_router(
    admin_reports.router, prefix=f"{settings.API_V1_STR}/admin", tags=["admin"]
)
app.include_router(moderation.router, prefix=settings.API_V1_STR, tags=["moderation"])
app.include_router(
    ranking.router, prefix=f"{settings.API_V1_STR}/ranking", tags=["ranking"]
)
app.include_router(users.router, prefix=f"{settings.API_V1_STR}/users", tags=["users"])
app.include_router(
    routes.router, prefix=f"{settings.API_V1_STR}/routes", tags=["routes"]
)
app.include_router(
    activities.router, prefix=f"{settings.API_V1_STR}/activities", tags=["activities"]
)
app.include_router(auth.router, prefix=f"{settings.API_V1_STR}/auth", tags=["auth"])
app.include_router(photos.router, prefix=settings.API_V1_STR, tags=["photos"])
