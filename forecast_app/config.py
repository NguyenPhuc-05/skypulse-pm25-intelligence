from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SHARED_OBSERVATION_HOST = "beijing-observation-simulator.onrender.com"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "SkyPulse PM2.5 Forecast"
    app_version: str = "0.1.0"
    environment: str = "development"
    debug: bool = False

    database_url: str = "sqlite+aiosqlite:///./data/forecast.db"
    auto_create_schema: bool = True

    observation_http_url: str = "https://beijing-observation-simulator.onrender.com"
    observation_ws_url: str = "wss://beijing-observation-simulator.onrender.com/ws/v1/live"
    observation_service_host: str | None = None
    enable_consumer: bool = True
    consumer_backoff_max_seconds: int = 60

    model_path: Path = Path("artifacts/model.joblib")
    feature_columns_path: Path = Path("artifacts/feature_columns.json")
    metrics_path: Path = Path("artifacts/metrics.json")
    model_version: str = "pm25-ensemble-v1"
    allow_model_fallback: bool = True
    model_api_url: str | None = None
    model_api_key: SecretStr | None = None
    model_api_timeout_seconds: float = Field(default=20, gt=0, le=90)
    model_api_retries: int = Field(default=2, ge=0, le=4)

    buffer_hours: int = Field(default=72, ge=25, le=720)
    forecast_horizon: int = Field(default=1, ge=1, le=24)
    model_timezone: str = "Asia/Shanghai"
    dashboard_refresh_seconds: int = Field(default=5, ge=2, le=60)

    jwt_secret: SecretStr | None = None
    client_id: str = "project-three-api"
    idp_api_url: str = "http://127.0.0.1:8001"
    verify_tokens_with_identity: bool = False
    identity_verification_cache_seconds: int = Field(default=30, ge=0, le=300)
    owner_email: str | None = None

    log_level: str = "INFO"

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @model_validator(mode="after")
    def validate_production_settings(self) -> Settings:
        if self.model_api_url and not (
            self.model_api_key and self.model_api_key.get_secret_value().strip()
        ):
            raise ValueError("MODEL_API_KEY is required when MODEL_API_URL is configured")
        if self.model_api_url:
            endpoint = urlsplit(self.model_api_url)
            if (
                not endpoint.hostname or endpoint.username or endpoint.password
                or endpoint.query or endpoint.fragment or endpoint.path.rstrip("/")
                or endpoint.scheme not in ({"https"} if self.is_production else {"http", "https"})
            ):
                raise ValueError("MODEL_API_URL must be an HTTP origin (HTTPS in production)")
        if not self.is_production:
            return self
        errors = []
        has_local_secret = (
            self.jwt_secret is not None and len(self.jwt_secret.get_secret_value().strip()) >= 32
        )
        if not has_local_secret and not self.verify_tokens_with_identity:
            errors.append("configure JWT_SECRET or enable VERIFY_TOKENS_WITH_IDENTITY")
        if not self.database_url.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
            errors.append("DATABASE_URL must use PostgreSQL")
        if not self.model_api_url:
            errors.append("MODEL_API_URL is required in production")
        if not self.idp_api_url.startswith("https://"):
            errors.append("IDP_API_URL must use HTTPS")
        if (
            self.effective_observation_http_url != f"https://{SHARED_OBSERVATION_HOST}"
            or self.effective_observation_ws_url != f"wss://{SHARED_OBSERVATION_HOST}/ws/v1/live"
        ):
            errors.append(f"Production must use the shared observation source {SHARED_OBSERVATION_HOST}")
        if errors:
            raise ValueError("Invalid production configuration: " + "; ".join(errors))
        return self

    @property
    def observation_source_host(self) -> str | None:
        return urlsplit(self.effective_observation_http_url).hostname

    @property
    def effective_observation_http_url(self) -> str:
        if self.observation_service_host:
            return f"https://{self.observation_service_host.strip().strip('/')}"
        return self.observation_http_url.rstrip("/")

    @property
    def effective_observation_ws_url(self) -> str:
        if self.observation_service_host:
            host = self.observation_service_host.strip().strip("/")
            return f"wss://{host}/ws/v1/live"
        return self.observation_ws_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
