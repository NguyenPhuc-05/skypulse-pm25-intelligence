from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_datetime: datetime
    pm25: FiniteFloat | None = None
    pm10: FiniteFloat | None = None
    so2: FiniteFloat | None = None
    no2: FiniteFloat | None = None
    co: FiniteFloat | None = None
    o3: FiniteFloat | None = None
    temperature: FiniteFloat | None = None
    pressure: FiniteFloat | None = None
    dew_point: FiniteFloat | None = None
    rain: FiniteFloat | None = None
    wind_speed: FiniteFloat | None = None
    wind_direction: str | None = None


class StationWindow(BaseModel):
    station: str = Field(min_length=1, max_length=80)
    observations: list[Observation]


class ForecastBatch(BaseModel):
    request_id: str | None = Field(default=None, max_length=128)
    horizon_hours: Literal[1] = 1
    windows: list[StationWindow] = Field(min_length=1)
