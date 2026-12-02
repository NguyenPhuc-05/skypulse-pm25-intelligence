from __future__ import annotations

import asyncio
import logging
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from math import sqrt
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import httpx
import pandas as pd
from sqlalchemy import desc, insert, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from forecast_app.config import Settings
from forecast_app.db import Database
from forecast_app.model_client import ModelClient
from forecast_app.models import ConsumerCheckpoint, Forecast, Observation, utcnow
from model_service.features import MEASUREMENT_COLUMNS, build_latest_feature

if TYPE_CHECKING:
    from model_service.model_service import ModelService

logger = logging.getLogger(__name__)

SOURCE_FIELD_MAP = {
    "PM2.5": "pm25",
    "PM10": "pm10",
    "SO2": "so2",
    "NO2": "no2",
    "CO": "co",
    "O3": "o3",
    "TEMP": "temperature",
    "PRES": "pressure",
    "DEWP": "dew_point",
    "RAIN": "rain",
    "WSPM": "wind_speed",
    "wd": "wind_direction",
}


def _insert_ignore_conflicts(
    model: type[Observation] | type[Forecast],
    rows: list[dict],
    *,
    dialect_name: str,
    conflict_columns: list[str],
):
    if dialect_name == "postgresql":
        return postgresql_insert(model).values(rows).on_conflict_do_nothing(
            index_elements=conflict_columns
        )
    if dialect_name == "sqlite":
        return sqlite_insert(model).values(rows).on_conflict_do_nothing(
            index_elements=conflict_columns
        )
    return insert(model).values(rows)


def _utc_datetime(value: object, timezone_name: str) -> datetime:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        timestamp = timestamp.tz_localize(ZoneInfo(timezone_name))
    return timestamp.tz_convert(UTC).to_pydatetime()


def _float_or_none(value: object) -> float | None:
    if value is None or pd.isna(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class RealtimeState:
    def __init__(
        self,
        database: Database,
        model: ModelService | None,
        settings: Settings,
        model_client: ModelClient | None = None,
    ) -> None:
        self.database = database
        self.model = model
        self.model_client = model_client
        self.prediction_task: asyncio.Task | None = None
        self.pending_forecast: tuple[str, int, list[dict]] | None = None
        self.settings = settings
        self.buffers: dict[str, deque[dict]] = defaultdict(lambda: deque(maxlen=settings.buffer_hours + 1))
        self.latest_by_station: dict[str, dict] = {}
        self.source_session_id: str | None = None
        self.last_sequence: int | None = None
        self.consumer_connected = False
        self.consumer_status = "starting"
        self.last_event_at: datetime | None = None
        self.last_error: str | None = None
        self.lock = asyncio.Lock()

    async def restore(self) -> None:
        async with self.database.sessions() as session:
            checkpoint = await session.get(ConsumerCheckpoint, 1)
            if checkpoint is None or checkpoint.last_sequence is None:
                return
            observations = (
                await session.scalars(
                    select(Observation)
                    .where(
                        Observation.source_session_id == checkpoint.source_session_id,
                        Observation.source_sequence.between(
                            checkpoint.last_sequence - self.settings.buffer_hours, checkpoint.last_sequence
                        ),
                    )
                    .order_by(Observation.source_sequence)
                )
            ).all()
            for item in observations:
                self.buffers[item.station].append(self._observation_to_row(item))

            latest_forecasts = (
                await session.scalars(
                    select(Forecast)
                    .where(Forecast.source_session_id == checkpoint.source_session_id)
                    .order_by(desc(Forecast.source_sequence))
                    .limit(100)
                )
            ).all()
            for forecast in latest_forecasts:
                self.latest_by_station.setdefault(
                    forecast.station,
                    self._forecast_to_dict(forecast),
                )

            self.source_session_id = checkpoint.source_session_id
            self.last_sequence = checkpoint.last_sequence
            self.consumer_status = "restored"
            self.last_event_at = checkpoint.last_event_at
            self.last_error = checkpoint.last_error

    async def mark_consumer(
        self,
        status: str,
        *,
        connected: bool,
        error: str | None = None,
    ) -> None:
        self.consumer_status = status
        self.consumer_connected = connected
        self.last_error = error
        async with self.database.sessions() as session:
            checkpoint = await session.get(ConsumerCheckpoint, 1)
            if checkpoint is None:
                checkpoint = ConsumerCheckpoint(id=1)
                session.add(checkpoint)
            checkpoint.status = status
            checkpoint.connected = connected
            checkpoint.last_error = error
            checkpoint.updated_at = utcnow()
            await session.commit()

    async def process_event(self, event: dict) -> bool:
        session_id = str(event.get("session_id") or event.get("sessionId") or "unknown")
        sequence = int(event.get("sequence", 0))
        source_time = _utc_datetime(
            event.get("source_datetime") or event.get("timestamp") or utcnow(),
            self.settings.model_timezone,
        )
        payload = event.get("observations") or event.get("data") or []
        if isinstance(payload, dict):
            payload = payload.get("observations", [])
        if not isinstance(payload, list) or not payload:
            return False

        normalized_rows = [
            self._normalize_observation(item, source_time)
            for item in payload
            if isinstance(item, dict) and (item.get("station") or item.get("station_name"))
        ]
        if not normalized_rows:
            return False

        async with self.lock:
            if session_id != self.source_session_id:
                self.buffers.clear()
                self.latest_by_station.clear()
                self.pending_forecast = None
                self.source_session_id = session_id
                self.last_sequence = None
            if self.last_sequence is not None and sequence <= self.last_sequence:
                return False

            async with self.database.sessions() as db_session:
                observation_rows = []
                for row in normalized_rows:
                    observation_values = {
                        key: value for key, value in row.items() if key != "raw_payload"
                    }
                    observation_rows.append(
                        {
                            "source_session_id": session_id,
                            "source_sequence": sequence,
                            "raw_payload": row["raw_payload"],
                            **observation_values,
                        }
                    )
                    buffer_row = {key: value for key, value in row.items() if key != "raw_payload"}
                    self.buffers[row["station"]].append(buffer_row)

                await db_session.execute(
                    _insert_ignore_conflicts(
                        Observation,
                        observation_rows,
                        dialect_name=self.database.engine.dialect.name,
                        conflict_columns=["source_session_id", "source_sequence", "station"],
                    )
                )

                await self._resolve_actuals(db_session, session_id, normalized_rows)

                forecast_rows = []
                for station, buffer in self.buffers.items():
                    if self.model is None:
                        break
                    feature = build_latest_feature(
                        pd.DataFrame(buffer),
                        timezone_name=self.settings.model_timezone,
                    )
                    if feature is None:
                        continue
                    prediction = self.model.predict([feature])[0]
                    forecast = Forecast(
                        source_session_id=session_id,
                        source_sequence=sequence,
                        station=station,
                        observation_time=source_time,
                        forecast_time=source_time + timedelta(hours=self.settings.forecast_horizon),
                        observed_pm25=_float_or_none(feature.get("pm25")),
                        predicted_pm25=prediction["prediction"],
                        lower_bound=prediction["lower_bound"],
                        upper_bound=prediction["upper_bound"],
                        horizon_hours=self.settings.forecast_horizon,
                        model_version=self.model.model_version,
                    )
                    forecast_rows.append(
                        {
                            column.name: getattr(forecast, column.name)
                            for column in Forecast.__table__.columns
                            if column.name != "id" and getattr(forecast, column.name) is not None
                        }
                    )
                    self.latest_by_station[station] = self._forecast_to_dict(forecast)

                if forecast_rows:
                    await db_session.execute(
                        _insert_ignore_conflicts(
                            Forecast,
                            forecast_rows,
                            dialect_name=self.database.engine.dialect.name,
                            conflict_columns=[
                                "source_session_id",
                                "source_sequence",
                                "station",
                                "model_version",
                            ],
                        )
                    )

                checkpoint = await db_session.get(ConsumerCheckpoint, 1)
                if checkpoint is None:
                    checkpoint = ConsumerCheckpoint(id=1)
                    db_session.add(checkpoint)
                checkpoint.source_session_id = session_id
                checkpoint.last_sequence = sequence
                checkpoint.connected = True
                checkpoint.status = "streaming"
                checkpoint.last_event_at = utcnow()
                checkpoint.last_error = None
                await db_session.commit()

            self.last_sequence = sequence
            self.last_event_at = utcnow()
            self.consumer_status = "streaming"
            self.consumer_connected = True
            self.last_error = None
            if self.model_client:
                windows = [
                    {
                        "station": station,
                        "observations": [
                            {
                                "source_datetime": row["source_datetime"].isoformat(),
                                **{field: row.get(field) for field in (*MEASUREMENT_COLUMNS, "wind_direction")},
                            }
                            for row in list(buffer)[-100:]
                        ],
                    }
                    for station, buffer in self.buffers.items()
                    if buffer and buffer[-1]["source_datetime"] == source_time
                ]
                if any(len(window["observations"]) >= 25 for window in windows):
                    self.pending_forecast = (session_id, sequence, windows)
                    if not self.prediction_task or self.prediction_task.done():
                        self.prediction_task = asyncio.create_task(self._run_predictions())
            return True

    async def _run_predictions(self) -> None:
        client = self.model_client
        if client is None:
            return
        while self.pending_forecast:
            session_id, sequence, windows = self.pending_forecast
            self.pending_forecast = None
            try:
                response = await asyncio.wait_for(
                    client.forecast(windows, f"{session_id}:{sequence}"),
                    timeout=self.settings.model_api_timeout_seconds * (self.settings.model_api_retries + 1) + 1,
                )
                await self._store_predictions(session_id, sequence, response)
            except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError) as exc:
                client.status = "down"
                client.last_error = type(exc).__name__
                logger.warning("Model API forecast failed: %s", type(exc).__name__)

    async def _store_predictions(self, session_id: str, sequence: int, response: dict) -> None:
        async with self.lock:
            if session_id != self.source_session_id:
                return
            forecasts = []
            for item in response["forecasts"]:
                if item["status"] != "ok":
                    continue
                forecast_time = _utc_datetime(item["forecast_time"], self.settings.model_timezone)
                actual = next(
                    (
                        row["pm25"]
                        for row in reversed(self.buffers.get(item["station"], ()))
                        if row["source_datetime"] == forecast_time
                    ),
                    None,
                )
                forecasts.append(Forecast(
                    source_session_id=session_id,
                    source_sequence=sequence,
                    station=item["station"],
                    model_version=response["model_version"],
                    horizon_hours=response["horizon_hours"],
                    observation_time=_utc_datetime(item["observation_time"], self.settings.model_timezone),
                    forecast_time=forecast_time,
                    observed_pm25=item["observed_pm25"],
                    predicted_pm25=item["predicted_pm25"],
                    lower_bound=item["lower_bound"],
                    upper_bound=item["upper_bound"],
                    actual_pm25=actual,
                    absolute_error=abs(actual - item["predicted_pm25"]) if actual is not None else None,
                ))
            if not forecasts:
                return
            rows = [
                {column.name: getattr(forecast, column.name) for column in Forecast.__table__.columns
                 if column.name != "id" and getattr(forecast, column.name) is not None}
                for forecast in forecasts
            ]
            # Bulk insert requires the same keys in every row.
            for row in rows:
                row.setdefault("actual_pm25", None)
                row.setdefault("absolute_error", None)
            async with self.database.sessions() as session:
                await session.execute(_insert_ignore_conflicts(
                    Forecast, rows, dialect_name=self.database.engine.dialect.name,
                    conflict_columns=["source_session_id", "source_sequence", "station", "model_version"],
                ))
                await session.commit()
            for forecast in forecasts:
                self.latest_by_station[forecast.station] = self._forecast_to_dict(forecast)

    async def history(self, station: str | None, limit: int = 120, *, source_session_id: str | None = None) -> list[dict]:
        query = select(Forecast).where(
            Forecast.source_session_id == (source_session_id or self.source_session_id)
        )
        if station:
            query = query.where(Forecast.station == station)
        query = query.order_by(Forecast.source_sequence.desc(), Forecast.id.desc()).limit(min(limit, 500))
        async with self.database.sessions() as session:
            rows = (await session.scalars(query)).all()
        return [self._forecast_to_dict(item) for item in reversed(rows)]

    async def observation_history(self, station: str, limit: int, source_session_id: str | None) -> list[dict]:
        query = (
            select(Observation)
            .where(Observation.source_session_id == source_session_id, Observation.station == station)
            .order_by(Observation.source_sequence.desc())
            .limit(limit)
        )
        async with self.database.sessions() as session:
            rows = (await session.scalars(query)).all()
        return [self._observation_to_row(item) for item in reversed(rows)]

    async def replay(self, hours: int) -> dict:
        session_id, last = self.source_session_id, self.last_sequence
        frames = {}
        if session_id is None or last is None:
            return {"source_session_id": session_id, "frames": []}
        minimum = last - hours
        async with self.database.sessions() as session:
            observations = (await session.scalars(
                select(Observation).where(
                    Observation.source_session_id == session_id,
                    Observation.source_sequence > minimum,
                    Observation.source_sequence <= last,
                ).order_by(Observation.source_sequence, Observation.station)
            )).all()
            predictions = (await session.scalars(
                select(Forecast).where(
                    Forecast.source_session_id == session_id,
                    Forecast.source_sequence >= minimum,
                    Forecast.source_sequence <= last,
                ).order_by(Forecast.id)
            )).all()
        target_values = {}
        for prediction in predictions:
            time = _utc_datetime(prediction.forecast_time, "UTC")
            target_values[time, prediction.station] = prediction.predicted_pm25
        for observation in observations:
            row = self._observation_to_row(observation)
            stamp = row["source_datetime"]
            frame = frames.setdefault(observation.source_sequence, {
                "sequence": observation.source_sequence,
                "source_datetime": stamp,
                "observations": [],
            })
            frame["observations"].append({
                **row,
                "forecast_for_hour": target_values.get((stamp, observation.station)),
            })
        return {"source_session_id": session_id, "frames": list(frames.values())}

    async def accuracy(self, station: str | None, window: int = 24) -> dict:
        source_session_id = self.source_session_id
        query = select(Forecast).where(
            Forecast.source_session_id == source_session_id,
            Forecast.actual_pm25.is_not(None),
        )
        if station:
            query = query.where(Forecast.station == station)
        query = query.order_by(Forecast.source_sequence.desc(), Forecast.id.desc())
        async with self.database.sessions() as session:
            rows = (await session.scalars(query.limit(window))).all()
        errors = [abs(row.actual_pm25 - row.predicted_pm25) for row in rows]
        count = len(errors)
        return {
            "station": station,
            "window": window,
            "source_session_id": source_session_id,
            "count": count,
            "mae": sum(errors) / count if count else None,
            "rmse": sqrt(sum(error**2 for error in errors) / count) if count else None,
            "last_reconciled": self._forecast_to_dict(rows[0]) if rows else None,
        }

    def latest_forecasts(self, station: str | None = None) -> list[dict]:
        if station:
            item = self.latest_by_station.get(station)
            return [item] if item else []
        return sorted(self.latest_by_station.values(), key=lambda item: item["station"])

    def latest_observations(self) -> list[dict]:
        return [list(buffer)[-1] for _, buffer in sorted(self.buffers.items()) if buffer]

    def status(self) -> dict:
        ready = sum(len(buffer) >= 25 for buffer in self.buffers.values())
        latest_forecast = max(
            (item["observation_time"] for item in self.latest_by_station.values()),
            default=None,
        )
        return {
            "consumer_connected": self.consumer_connected,
            "consumer_status": self.consumer_status,
            "source_session_id": self.source_session_id,
            "last_sequence": self.last_sequence,
            "last_event_at": self.last_event_at,
            "last_error": self.last_error,
            "buffer_ready_stations": ready,
            "station_count": len(self.buffers),
            "buffer_depths": {station: len(buffer) for station, buffer in sorted(self.buffers.items())},
            "latest_forecast_at": latest_forecast,
        }

    async def _resolve_actuals(self, session, session_id: str, rows: list[dict]) -> None:
        actuals = {row["station"]: float(row["pm25"]) for row in rows if row.get("pm25") is not None}
        if not actuals:
            return
        source_time = rows[0]["source_datetime"]
        forecasts = (
            await session.scalars(
                select(Forecast).where(
                    Forecast.source_session_id == session_id,
                    Forecast.station.in_(actuals),
                    Forecast.forecast_time == source_time,
                    Forecast.actual_pm25.is_(None),
                )
            )
        ).all()
        for forecast in forecasts:
            actual = actuals[forecast.station]
            forecast.actual_pm25 = actual
            forecast.absolute_error = abs(actual - forecast.predicted_pm25)

    @staticmethod
    def _normalize_observation(item: dict, source_time: datetime) -> dict:
        normalized = {SOURCE_FIELD_MAP.get(key, key): value for key, value in item.items()}
        row = {
            "station": str(normalized.get("station") or normalized.get("station_name")),
            "source_datetime": source_time,
            "wind_direction": normalized.get("wind_direction"),
            "raw_payload": item.copy(),
        }
        for column in MEASUREMENT_COLUMNS:
            row[column] = _float_or_none(normalized.get(column))
        return row

    @staticmethod
    def _observation_to_row(item: Observation) -> dict:
        source_datetime = item.source_datetime
        if source_datetime.tzinfo is None:
            source_datetime = source_datetime.replace(tzinfo=UTC)
        return {
            "station": item.station,
            "source_datetime": source_datetime,
            **{column: getattr(item, column) for column in MEASUREMENT_COLUMNS},
            "wind_direction": item.wind_direction,
        }

    @staticmethod
    def _forecast_to_dict(item: Forecast) -> dict:
        return {
            "station": item.station,
            "observation_time": item.observation_time,
            "forecast_time": item.forecast_time,
            "observed_pm25": item.observed_pm25,
            "predicted_pm25": item.predicted_pm25,
            "lower_bound": item.lower_bound,
            "upper_bound": item.upper_bound,
            "actual_pm25": item.actual_pm25,
            "absolute_error": item.absolute_error,
            "horizon_hours": item.horizon_hours,
            "model_version": item.model_version,
            "source_session_id": item.source_session_id,
            "source_sequence": item.source_sequence,
        }
