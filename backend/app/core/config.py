from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional


PLACEHOLDER_SECRETS = {
    "your-secret-key-for-development-change-in-prod",
    "your_secret_key_for_development_change_in_prod",
}


def _is_review_code(code: str) -> bool:
    return (
        len(code) == 6
        and code.isascii()
        and code.isdigit()
        and len(set(code)) > 1
        and code not in "01234567890"
        and code not in "09876543210"
    )


class Settings(BaseSettings):
    # "development" allows the shortcuts listed in unsafe_settings. Anything else is
    # treated as production, so forgetting to set it is safe.
    ENVIRONMENT: str = "production"

    PROJECT_NAME: str = "Ometto"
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
    # When set, webhook events for any other subscription are refused
    STRAVA_WEBHOOK_SUBSCRIPTION_ID: Optional[int] = None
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
    # Without SMTP_HOST, sign-in emails are written to the log in development, and
    # email sign-in is unavailable in production.
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587  # STARTTLS, or implicit TLS on 465
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    EMAIL_FROM: str = "Ometto <no-reply@localhost>"

    # One address that signs in with a fixed code and is sent no email, for app store
    # reviewers, who can't read ours. Off unless both are set.
    REVIEW_EMAIL: Optional[str] = None
    REVIEW_CODE: Optional[str] = None

    # Google and Apple sign-in. Each is offered once all of its values are set.
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    APPLE_TEAM_ID: Optional[str] = None
    APPLE_KEY_ID: Optional[str] = None
    # The text of the .p8 file, with \n for its line breaks
    APPLE_PRIVATE_KEY: Optional[str] = None
    APPLE_BUNDLE_ID: str = "com.krishjp.cairn"  # For the iOS app
    APPLE_SERVICES_ID: Optional[str] = None  # For the website

    # Header in which a trusted proxy puts the visitor's address, such as
    # CF-Connecting-IP behind Cloudflare. Leave unset without a proxy: visitors could
    # fake the header to get around the sign-in limits.
    CLIENT_IP_HEADER: Optional[str] = None

    # GPX uploads
    GPX_MAX_BYTES: int = 10 * 1024 * 1024

    # Matching Constants
    MATCH_OVERLAP_THRESHOLD: float = 0.8
    MATCH_BUFFER_METERS: float = 20.0  # On the ground

    # Ranking Constants (TrueSkill)
    RANKING_BETA: float = 1.0  # Distinguishability (performance noise)
    RANKING_TAU: float = 0.05  # Dynamics (sigma floor/drift)
    RANKING_DRAW_PROB: float = 0.05  # Probability of a tie
    RANKING_INITIAL_SIGMA: float = 1.0
    RANKING_CALIBRATION_THRESHOLD: int = 5

    # Dynamic Bucket Percentiles (Must sum to 1.0)
    NGROK_AUTHTOKEN: Optional[str] = None
    NGROK_URL: Optional[str] = None

    model_config = SettingsConfigDict(
        env_file=".env", case_sensitive=True, extra="ignore"
    )

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT == "development"

    def unsafe_settings(self) -> list[str]:
        """Settings that would let someone sign in as another person in production."""
        problems = []
        if self.SECRET_KEY in PLACEHOLDER_SECRETS or len(self.SECRET_KEY) < 32:
            problems.append(
                "SECRET_KEY must be a random value of 32 or more characters"
            )
        if self.STRAVA_MOCK:
            problems.append("STRAVA_MOCK must be off")
        entries = [e.strip() for e in self.ALLOWED_REDIRECT_ORIGINS.split(",")]
        if any(e.startswith("exp:") for e in entries):
            problems.append("ALLOWED_REDIRECT_ORIGINS must not include exp://")
        if (self.REVIEW_EMAIL or self.REVIEW_CODE) and not (
            self.REVIEW_EMAIL and _is_review_code(self.REVIEW_CODE or "")
        ):
            problems.append(
                "REVIEW_EMAIL and REVIEW_CODE go together, and the code is six "
                "digits that aren't all alike or in a row"
            )
        return problems


settings = Settings()
