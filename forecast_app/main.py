from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from forecast_app.auth import get_current_user, require_owner
from forecast_app.config import Settings, get_settings
from forecast_app.consumer import consume_forever
from forecast_app.db import Database
from forecast_app.pca import project_windows
from forecast_app.schemas import DashboardConfig, ForecastResponse, HealthResponse
from forecast_app.state import RealtimeState
from model_service.model_service import ModelService

PACKAGE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(PACKAGE_DIR / "templates"))


def create_app(settings_override: Settings | None = None) -> FastAPI:
    settings = settings_override or get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database = Database(settings.database_url)
        if settings.auto_create_schema:
            await database.create_schema()
        model = ModelService(
            settings.model_path,
            settings.feature_columns_path,
            settings.metrics_path,
            settings.model_version,
            allow_fallback=settings.allow_model_fallback,
        )
        state = RealtimeState(database, model, settings)
        await state.restore()
        app.state.database = database
        app.state.model = model
        app.state.realtime = state
        app.state.consumer_task = None
        if settings.enable_consumer:
            app.state.consumer_task = asyncio.create_task(consume_forever(state, settings))
        yield
        if app.state.consumer_task:
            app.state.consumer_task.cancel()
            try:
                await app.state.consumer_task
            except asyncio.CancelledError:
                pass
        await database.dispose()

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Realtime PM2.5 forecasting for 12 Beijing monitoring stations.",
        lifespan=lifespan,
    )
    app.mount("/static", StaticFiles(directory=str(PACKAGE_DIR / "static")), name="static")

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def dashboard(request: Request):
        return templates.TemplateResponse(
            request=request,
            name="dashboard.html",
            context={"app_name": settings.app_name},
        )

    @app.get("/health", response_model=HealthResponse)
    async def health(request: Request):
        state = _state(request)
        status = state.status()
        model = request.app.state.model.metadata()
        database_connected = await request.app.state.database.ping()
        healthy = (model["model_loaded"] or model["fallback_active"]) and database_connected
        return {
            "status": "ok" if healthy else "degraded",
            "app_version": settings.app_version,
            "model_loaded": model["model_loaded"],
            "fallback_active": model["fallback_active"],
            "database_connected": database_connected,
            "observation_source": {
                "host": settings.observation_source_host,
                "source_session_id": status["source_session_id"],
                "last_sequence": status["last_sequence"],
                "status": status["consumer_status"],
            },
            **{
                key: status[key]
                for key in (
                    "consumer_connected",
                    "consumer_status",
                    "source_session_id",
                    "last_sequence",
                    "buffer_ready_stations",
                    "latest_forecast_at",
                )
            },
        }

    @app.get("/api/v1/config", response_model=DashboardConfig)
    async def dashboard_config():
        return {
            "app_name": settings.app_name,
            "app_version": settings.app_version,
            "idp_api_url": settings.idp_api_url.rstrip("/"),
            "client_id": settings.client_id,
            "refresh_seconds": settings.dashboard_refresh_seconds,
        }

    @app.get("/api/v1/model")
    async def model_metadata(
        request: Request,
        _user: dict = Depends(get_current_user),
    ):
        return request.app.state.model.metadata()

    @app.get("/api/v1/forecasts/latest", response_model=ForecastResponse)
    async def latest_forecasts(
        request: Request,
        station: str | None = None,
        _user: dict = Depends(get_current_user),
    ):
        forecasts = _state(request).latest_forecasts(station)
        return {
            "generated_at": datetime.now(UTC),
            "count": len(forecasts),
            "forecasts": forecasts,
        }

    @app.get("/api/v1/forecasts/{station}")
    async def station_forecast(
        station: str,
        request: Request,
        _user: dict = Depends(get_current_user),
    ):
        records = _state(request).latest_forecasts(station)
        if not records:
            raise HTTPException(status_code=404, detail="Station forecast not ready")
        return records[0]

    @app.get("/api/v1/observations/latest")
    async def latest_observations(
        request: Request,
        _user: dict = Depends(get_current_user),
    ):
        observations = _state(request).latest_observations()
        return {"count": len(observations), "observations": observations}

    @app.get("/api/v1/status")
    async def realtime_status(
        request: Request,
        _user: dict = Depends(get_current_user),
    ):
        return _state(request).status()

    @app.get("/api/v1/pca")
    async def pca_projection(
        request: Request,
        _user: dict = Depends(get_current_user),
    ):
        runtime = _state(request)
        async with runtime.lock:
            snapshot = {station: tuple(rows) for station, rows in runtime.buffers.items()}
            sequence = runtime.last_sequence
        result = await run_in_threadpool(project_windows, snapshot)
        return {**result, "source_sequence": sequence}

    @app.get("/api/v1/profile")
    async def profile(user: dict = Depends(get_current_user)):
        return user

    @app.get("/api/v1/admin/overview")
    async def admin_overview(request: Request, owner: dict = Depends(require_owner)):
        runtime = _state(request).status()
        runtime.pop("last_error", None)
        return runtime

    @app.get("/api/v1/history")
    async def forecast_history(
        request: Request,
        station: str | None = None,
        limit: int = Query(default=120, ge=1, le=500),
        _user: dict = Depends(get_current_user),
    ):
        records = await _state(request).history(station, limit)
        return {"count": len(records), "history": records}

    return app


def _state(request: Request) -> RealtimeState:
    return request.app.state.realtime


app = create_app()
