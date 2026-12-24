from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.v1.endpoints import activities, strava, admin, ranking, users, routes, auth
from app.core.config import settings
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

app = FastAPI(title=settings.PROJECT_NAME)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check():
    return {"status": "ok"}


app.include_router(
    strava.router, prefix=f"{settings.API_V1_STR}/strava", tags=["strava"]
)
app.include_router(admin.router, prefix=f"{settings.API_V1_STR}/admin", tags=["admin"])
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
app.include_router(
    auth.router, prefix=f"{settings.API_V1_STR}/auth", tags=["auth"]
)
