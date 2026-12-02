from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ForecastRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    station: str
    observation_time: datetime
    forecast_time: datetime
    observed_pm25: float | None = None
    predicted_pm25: float
    lower_bound: float | None = None
    upper_bound: float | None = None
    actual_pm25: float | None = None
    absolute_error: float | None = None
    horizon_hours: int
    model_version: str
    source_session_id: str
    source_sequence: int


class ForecastResponse(BaseModel):
    generated_at: datetime
    count: int
    forecasts: list[ForecastRecord]


class ObservationSourceStatus(BaseModel):
    host: str | None
    source_session_id: str | None = None
    last_sequence: int | None = None
    status: str


class HealthResponse(BaseModel):
    status: str
    app_version: str
    model_loaded: bool
    fallback_active: bool
    database_connected: bool
    consumer_connected: bool
    consumer_status: str
    source_session_id: str | None = None
    last_sequence: int | None = None
    buffer_ready_stations: int = 0
    latest_forecast_at: datetime | None = None
    observation_source: ObservationSourceStatus
    model_api: dict | None = None


class DashboardConfig(BaseModel):
    app_name: str
    app_version: str
    idp_api_url: str
    client_id: str
    refresh_seconds: int = Field(ge=2)
