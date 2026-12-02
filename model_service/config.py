from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    model_path: Path = Path("artifacts/model.joblib")
    feature_columns_path: Path = Path("artifacts/feature_columns.json")
    metrics_path: Path = Path("artifacts/metrics.json")
    model_api_key: SecretStr | None = None
    model_timezone: str = "Asia/Shanghai"
    max_stations: int = Field(default=12, ge=1, le=48)
    max_rows_per_station: int = Field(default=100, ge=25, le=720)

    @field_validator("model_timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except KeyError as exc:
            raise ValueError("Múi giờ không hợp lệ") from exc
        return value
