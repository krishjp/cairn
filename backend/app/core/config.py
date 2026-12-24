from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


class Settings(BaseSettings):
    PROJECT_NAME: str = "Cairn"
    API_V1_STR: str = "/api/v1"

    POSTGRES_USER: str = "cairn_user"
    POSTGRES_PASSWORD: str = "cairn_password"
    POSTGRES_DB: str = "cairn_db"
    DATABASE_URL: str = "postgresql://cairn_user:cairn_password@db:5432/cairn_db"

    # JWT Settings
    SECRET_KEY: str = "your-secret-key-for-development-change-in-prod"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 1 week

    # Fakes Strava for local development. Anyone can log in as the mock hiker, so
    # never turn this on in production.
    STRAVA_MOCK: bool = False
    STRAVA_CLIENT_ID: Optional[str] = None
    STRAVA_CLIENT_SECRET: Optional[str] = None
    STRAVA_WEBHOOK_VERIFY_TOKEN: Optional[str] = None
    STRAVA_REDIRECT_URI: str = "http://localhost:8000/api/v1/strava/callback"

    # Comma-separated places the OAuth flow may send a login token to. An entry
    # with only a scheme (custom app schemes) allows any host/path; http(s) entries
    # must name a host and match scheme, host and port exactly.
    # exp:// is for Expo Go and should be removed in production.
    ALLOWED_REDIRECT_ORIGINS: str = (
        "cairn-app://,http://localhost:8081,http://localhost:19006,exp://"
    )

    # Email sign-in. PUBLIC_API_URL is this server as a phone or browser reaches it.
    PUBLIC_API_URL: str = "http://localhost:8000"
    # Without SMTP_HOST, sign-in emails are written to the log instead of sent, so
    # set it in production.
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587  # STARTTLS, or implicit TLS on 465
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    EMAIL_FROM: str = "Cairn <no-reply@localhost>"

    # GPX uploads
    GPX_MAX_BYTES: int = 10 * 1024 * 1024

    # Matching Constants
    MATCH_OVERLAP_THRESHOLD: float = 0.8
    MATCH_BUFFER_METERS: float = 20.0
    MATCH_SEARCH_RADIUS_METERS: float = 500.0

    # Ranking Constants (TrueSkill)
    RANKING_BETA: float = 1.0  # Distinguishability (performance noise)
    RANKING_TAU: float = 0.05  # Dynamics (sigma floor/drift)
    RANKING_DRAW_PROB: float = 0.05  # Probability of a tie
    RANKING_INITIAL_SIGMA: float = 1.0
    RANKING_CALIBRATION_THRESHOLD: int = 5

    # Dynamic Bucket Percentiles (Must sum to 1.0)
    RANKING_PERCENTILE_PEAK: float = 0.25  # Top 25%
    RANKING_PERCENTILE_HIKE: float = 0.50  # Next 50%
    NGROK_AUTHTOKEN: Optional[str] = None
    NGROK_URL: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=".env", case_sensitive=True, extra="ignore"
    )


settings = Settings()
