import hashlib
import logging
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import psutil
from fastapi import Depends, FastAPI, HTTPException

from model_service.auth import require_model_key
from model_service.config import ModelSettings
from model_service.features import LAGS, MEASUREMENT_COLUMNS, build_latest_feature
from model_service.model_service import ModelService
from model_service.schemas import ForecastBatch
from model_service.spatial import SPATIAL_FEATURES, WIND_FEATURES

logger = logging.getLogger(__name__)
MIN_ROWS = max(LAGS) + 1


def create_app(settings: ModelSettings | None = None) -> FastAPI:
    settings = settings or ModelSettings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.started = time.monotonic()
        app.state.model = None
        app.state.artifact_sha256 = None
        try:
            model = ModelService(
                settings.model_path, settings.feature_columns_path, settings.metrics_path, "unknown"
            )
            with settings.model_path.open("rb") as artifact:
                app.state.artifact_sha256 = hashlib.file_digest(artifact, "sha256").hexdigest()
            app.state.model = model
        except Exception:
            logger.exception("Không thể nạp hiện vật mô hình")
        yield

    app = FastAPI(title="SkyPulse · API mô hình dự báo", lifespan=lifespan)
    app.state.settings = settings

    def loaded_model() -> ModelService:
        if app.state.model is None:
            raise HTTPException(503, "Mô hình chưa sẵn sàng")
        return app.state.model

    @app.get("/health")
    def health():
        model = app.state.model
        return {
            "status": "ok" if model else "degraded",
            "model_loaded": model is not None,
            "model_version": model.model_version if model else None,
            "model_name": model.model_name if model else None,
            "feature_count": len(model.feature_columns) if model else None,
            "artifact_sha256": app.state.artifact_sha256,
            "uptime_seconds": round(time.monotonic() - app.state.started, 2),
            "rss_mb": round(psutil.Process().memory_info().rss / 1024**2, 2),
        }

    @app.get("/api/v1/model")
    def metadata(model: ModelService = Depends(loaded_model)):
        return model.metadata()

    @app.get("/api/v1/features/schema")
    def feature_schema(model: ModelService = Depends(loaded_model)):
        return {
            "feature_columns": model.feature_columns,
            "min_history_hours": MIN_ROWS,
            "horizon_hours": 1,
            "model_timezone": settings.model_timezone,
            "observation_columns": ["source_datetime", *MEASUREMENT_COLUMNS, "wind_direction"],
        }

    @app.post("/api/v1/forecast", dependencies=[Depends(require_model_key)])
    def forecast(batch: ForecastBatch, model: ModelService = Depends(loaded_model)):
        started = time.perf_counter()
        if len(batch.windows) > settings.max_stations or any(
            len(window.observations) > settings.max_rows_per_station for window in batch.windows
        ):
            raise HTTPException(413, "Lô quan trắc vượt giới hạn số trạm hoặc số dòng")
        if len({window.station for window in batch.windows}) != len(batch.windows):
            raise HTTPException(422, "Mỗi trạm chỉ được xuất hiện một lần")

        features = []
        ready = []
        forecasts = []
        timezone = ZoneInfo(settings.model_timezone)
        station_rows = {}
        for window in batch.windows:
            rows = []
            for observation in window.observations:
                row = observation.model_dump()
                timestamp = observation.source_datetime
                row["source_datetime"] = (timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=timezone)).astimezone(UTC)
                rows.append({**row, "station": window.station})
            station_rows[window.station] = rows
        wind = any(column in model.feature_columns for column in WIND_FEATURES)
        spatial = any(column in model.feature_columns for column in SPATIAL_FEATURES)
        for station, rows in station_rows.items():
            times = [row["source_datetime"] for row in rows]
            if any(left >= right for left, right in zip(times, times[1:], strict=False)):
                raise HTTPException(422, f"Quan trắc của {station} phải theo thời gian tăng dần")
            contiguous = all(
                right - left == timedelta(hours=1)
                for left, right in zip(times[-MIN_ROWS:-1], times[-MIN_ROWS + 1:], strict=False)
            )
            feature = None
            if len(rows) >= MIN_ROWS and contiguous:
                peers = [
                    item for peer, samples in station_rows.items() if peer != station
                    for item in samples if times[-1] - timedelta(hours=6) <= item["source_datetime"] <= times[-1]
                ] if spatial else []
                feature = build_latest_feature(
                    pd.DataFrame(rows), settings.model_timezone,
                    wind=wind, spatial=spatial, peers=pd.DataFrame(peers) if peers else None,
                )
            result = {"station": station, "predicted_pm25": None}
            forecasts.append(result)
            if feature is None:
                result.update(status="insufficient_history", reason="Cần 25 giờ PM2.5 liên tiếp")
                continue
            result.update(
                status="ok",
                observation_time=times[-1],
                forecast_time=times[-1] + timedelta(hours=1),
                observed_pm25=rows[-1]["pm25"],
            )
            features.append(feature)
            ready.append(result)
        if features:
            for result, prediction in zip(ready, model.predict(features), strict=True):
                result.update(
                    predicted_pm25=prediction["prediction"],
                    lower_bound=prediction["lower_bound"],
                    upper_bound=prediction["upper_bound"],
                )
        logger.info("Dự báo %s trạm trong %.1f ms", len(batch.windows), (time.perf_counter() - started) * 1000)
        return {
            "request_id": batch.request_id,
            "generated_at": datetime.now(UTC),
            "model_name": model.model_name,
            "model_version": model.model_version,
            "horizon_hours": batch.horizon_hours,
            "forecasts": forecasts,
        }

    return app


app = create_app()
