from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    buffer_hours: int = Field(default=72, ge=25, le=720)
    forecast_horizon: int = Field(default=1, ge=1, le=24)
    model_timezone: str = "Asia/Shanghai"
    dashboard_refresh_seconds: int = Field(default=5, ge=2, le=60)

    jwt_secret: SecretStr | None = None
    client_id: str = "project-three-api"
    idp_api_url: str = "http://127.0.0.1:8001"
    owner_email: str | None = None

    log_level: str = "INFO"

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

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
