import math
import re
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Always resolve paths relative to the repository so the project works
# identically on any computer or folder location.
APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
DATA_DIR = BACKEND_DIR / "data" / "twiggy_genie_v1"
DEFAULT_DB_PATH = BACKEND_DIR / "twiggy.db"
DEVELOPMENT_JWT_SECRET = "twiggy-genie-local-dev-secret-change-in-production"
MIN_PRODUCTION_JWT_SECRET_LENGTH = 43
MIN_PRODUCTION_JWT_SECRET_UNIQUE_CHARACTERS = 16
MIN_PRODUCTION_JWT_SECRET_ENTROPY_PER_CHARACTER = 4.0
KNOWN_INSECURE_JWT_SECRETS = frozenset(
    {
        DEVELOPMENT_JWT_SECRET,
        "change-me-to-a-long-random-string-in-production",
        "change-me",
        "changeme",
        "secret",
        "password",
        "your-secret-key",
    }
)
PREDICTABLE_SECRET_SEQUENCES = (
    "abcdefghijklmnopqrstuvwxyz",
    "zyxwvutsrqponmlkjihgfedcba",
    "0123456789",
    "9876543210",
    "qwertyuiop",
    "poiuytrewq",
    "asdfghjkl",
    "lkjhgfdsa",
    "zxcvbnm",
    "mnbvcxz",
)


def _is_weak_production_jwt_secret(secret: str) -> bool:
    if (
        len(secret) < MIN_PRODUCTION_JWT_SECRET_LENGTH
        or secret.casefold() in KNOWN_INSECURE_JWT_SECRETS
        or re.fullmatch(r"[A-Za-z0-9_-]+", secret) is None
        or re.search(r"(.)\1{3,}", secret) is not None
        or len(set(secret)) < MIN_PRODUCTION_JWT_SECRET_UNIQUE_CHARACTERS
    ):
        return True

    frequencies = [count / len(secret) for count in Counter(secret).values()]
    shannon_entropy = -sum(frequency * math.log2(frequency) for frequency in frequencies)
    if shannon_entropy < MIN_PRODUCTION_JWT_SECRET_ENTROPY_PER_CHARACTER:
        return True

    normalized = secret.casefold()
    for sequence in PREDICTABLE_SECRET_SEQUENCES:
        if any(sequence[index:index + 8] in normalized for index in range(len(sequence) - 7)):
            return True

    return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Twiggy Genie"
    app_env: Literal["development", "production"] = "development"
    database_url: str = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"

    jwt_secret: str = DEVELOPMENT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 1440

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    # Asked when gemini_model fails, for example at its rate limit. Google counts limits per model. Empty: none.
    gemini_fallback_model: str = "gemini-3.1-flash-lite"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    order_sim_step_seconds: int = 15
    high_value_order_threshold: int = 2000
    confirmation_token_ttl_minutes: int = 10

    gst_rate: float = 0.05
    base_delivery_fee: float = 25.0
    per_km_delivery_fee: float = 6.0
    avg_city_speed_kmh: float = 22.0
    rider_pickup_buffer_minutes: int = 6

    demo_users_per_hour: int = 200

    # Off: only the dataset's is_open flag closes a restaurant. On: opening hours in India time count too.
    enforce_opening_hours: bool = False

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @model_validator(mode="after")
    def validate_production_jwt_secret(self) -> "Settings":
        secret = self.jwt_secret.strip()
        if self.is_production and _is_weak_production_jwt_secret(secret):
            raise ValueError(
                "APP_ENV=production requires a securely generated URL-safe JWT_SECRET "
                f"with at least {MIN_PRODUCTION_JWT_SECRET_LENGTH} characters and no known, "
                "repeated, predictable, or low-diversity pattern. Length alone does not "
                "prove cryptographic strength. Generate one with "
                '`python -c "import secrets; print(secrets.token_urlsafe(32))"`.'
            )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_database_url(self) -> str:
        """Resolve local SQLite paths and normalize PostgreSQL URLs for psycopg 3."""
        url = self.database_url.strip()
        if url.startswith("sqlite:///./"):
            rel = url[len("sqlite:///./"):]
            return f"sqlite:///{(BACKEND_DIR / rel).as_posix()}"
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://"):]
        return url


settings = Settings()
