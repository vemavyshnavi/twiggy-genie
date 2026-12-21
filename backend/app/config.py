from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


# Always resolve paths relative to the repository so the project works
# identically on any computer or folder location.
APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
DATA_DIR = BACKEND_DIR / "data" / "twiggy_genie_v1"
DEFAULT_DB_PATH = BACKEND_DIR / "twiggy.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Twiggy Genie"
    database_url: str = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"

    jwt_secret: str = "twiggy-genie-local-dev-secret-change-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expires_minutes: int = 1440

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    order_sim_step_seconds: int = 15
    high_value_order_threshold: int = 2000
    confirmation_token_ttl_minutes: int = 10

    gst_rate: float = 0.05
    base_delivery_fee: float = 25.0
    per_km_delivery_fee: float = 6.0
    avg_city_speed_kmh: float = 22.0
    rider_pickup_buffer_minutes: int = 6

    demo_user_email: str = "demo@twiggy.in"
    demo_user_password: str = "Twiggy@2026"
    demo_mcp_token: str = "twg_demo_local_mcp_token_2026"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def resolved_database_url(self) -> str:
        """Resolve relative sqlite:///./foo.db paths against BACKEND_DIR for portability."""
        url = self.database_url.strip()
        if url.startswith("sqlite:///./"):
            rel = url[len("sqlite:///./"):]
            return f"sqlite:///{(BACKEND_DIR / rel).as_posix()}"
        if url.startswith("postgres://"):
            return "postgresql://" + url[len("postgres://"):]
        return url


settings = Settings()
