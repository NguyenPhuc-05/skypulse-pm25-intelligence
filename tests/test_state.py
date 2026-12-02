from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from forecast_app.config import Settings
from forecast_app.db import Database
from forecast_app.model_client import ModelClient
from forecast_app.models import Forecast, Observation
from forecast_app.state import RealtimeState
from model_service.config import ModelSettings
from model_service.main import create_app as create_model_app
from model_service.model_service import ModelService


def event(sequence: int, timestamp: datetime, session: str = "session-a") -> dict:
    return {
        "session_id": session,
        "sequence": sequence,
        "source_datetime": timestamp.isoformat(),
        "observations": [
            {
                "station": "Dongsi",
                "pm25": 20 + sequence,
                "pm10": 35 + sequence,
                "so2": 8,
                "no2": 22,
                "co": 600,
                "o3": 40,
                "temperature": 18,
                "pressure": 1012,
                "dew_point": 7,
                "rain": 0,
                "wind_speed": 2.4,
            }
        ],
    }


@pytest.mark.asyncio
async def test_duplicate_session_and_buffer_recovery(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'state.db'}",
        enable_consumer=False,
        allow_model_fallback=True,
        buffer_hours=48,
    )
    database = Database(settings.database_url)
    await database.create_schema()
    model = ModelService(
        Path("missing.joblib"),
        Path("missing-features.json"),
        Path("missing-metrics.json"),
        "test-v1",
        allow_fallback=True,
    )
    state = RealtimeState(database, model, settings)
    start = datetime.now(UTC) - timedelta(hours=25)
    for sequence in range(26):
        assert await state.process_event(event(sequence, start + timedelta(hours=sequence)))
    assert len(state.latest_forecasts()) == 1
    accuracy = await state.accuracy("Dongsi", window=24)
    assert accuracy["count"] > 0
    assert accuracy["mae"] >= 0
    assert accuracy["last_reconciled"]["actual_pm25"] is not None

    recovered = RealtimeState(database, model, settings)
    await recovered.restore()
    assert recovered.source_session_id == "session-a"
    assert recovered.last_sequence == 25
    assert recovered.status()["buffer_depths"]["Dongsi"] == 26
    assert len(recovered.latest_forecasts()) == 1

    assert await state.process_event(event(25, start + timedelta(hours=25))) is False
    assert await state.process_event(event(1, start + timedelta(hours=26), "session-b")) is True
    assert state.source_session_id == "session-b"
    assert state.status()["buffer_depths"]["Dongsi"] == 1
    assert await state.history("Dongsi") == []
    async with database.sessions() as session:
        old = await session.scalar(select(Forecast).where(
            Forecast.source_session_id == "session-a",
            Forecast.source_sequence == 25,
        ))
        assert old.actual_pm25 is None
    for sequence in range(2, 27):
        assert await state.process_event(event(
            sequence, start + timedelta(hours=25 + sequence), "session-b"
        ))
    history = await state.history("Dongsi")
    assert history and all(row["source_session_id"] == "session-b" for row in history)
    assert [row["source_sequence"] for row in history] == sorted(row["source_sequence"] for row in history)
    replay = await state.replay(3)
    assert replay["source_session_id"] == "session-b"
    assert [frame["sequence"] for frame in replay["frames"]] == [24, 25, 26]
    assert replay["frames"][-1]["observations"][0]["forecast_for_hour"] is not None
    await database.dispose()


@pytest.mark.asyncio
async def test_event_without_valid_observations_is_ignored(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'invalid.db'}",
        enable_consumer=False,
        allow_model_fallback=True,
    )
    database = Database(settings.database_url)
    await database.create_schema()
    model = ModelService(
        Path("missing.joblib"),
        Path("missing-features.json"),
        Path("missing-metrics.json"),
        "test-v1",
        allow_fallback=True,
    )
    state = RealtimeState(database, model, settings)

    assert await state.process_event({"sequence": 1, "observations": [None, "invalid"]}) is False
    assert state.source_session_id is None
    assert state.status()["station_count"] == 0
    await database.dispose()


@pytest.mark.asyncio
async def test_rolling_deploy_duplicate_is_idempotent(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'rolling.db'}",
        enable_consumer=False,
        allow_model_fallback=True,
        buffer_hours=48,
    )
    database = Database(settings.database_url)
    await database.create_schema()
    model = ModelService(
        Path("missing.joblib"),
        Path("missing-features.json"),
        Path("missing-metrics.json"),
        "test-v1",
        allow_fallback=True,
    )
    old_instance = RealtimeState(database, model, settings)
    start = datetime.now(UTC) - timedelta(hours=25)
    for sequence in range(25):
        assert await old_instance.process_event(event(sequence, start + timedelta(hours=sequence)))

    new_instance = RealtimeState(database, model, settings)
    await new_instance.restore()
    duplicate_event = event(25, start + timedelta(hours=25))
    results = [
        await old_instance.process_event(duplicate_event),
        await new_instance.process_event(duplicate_event),
    ]

    assert results == [True, True]
    async with database.sessions() as session:
        observation_count = await session.scalar(
            select(func.count()).select_from(Observation).where(
                Observation.source_session_id == "session-a",
                Observation.source_sequence == 25,
            )
        )
        forecast_count = await session.scalar(
            select(func.count()).select_from(Forecast).where(
                Forecast.source_session_id == "session-a",
                Forecast.source_sequence == 25,
                Forecast.model_version == "test-v1",
            )
        )
    assert observation_count == 1
    assert forecast_count == 1
    await database.dispose()


@pytest.mark.asyncio
async def test_remote_model_outage_preserves_data_and_recovers(tmp_path: Path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'remote.db'}",
        enable_consumer=False,
        model_api_retries=0,
    )
    app = create_model_app(ModelSettings(model_api_key=SecretStr("test-only")))
    database = Database(settings.database_url)
    await database.create_schema()
    async with app.router.lifespan_context(app):
        asgi = httpx.ASGITransport(app=app)
        offline = True

        async def handle(request: httpx.Request):
            if offline:
                return httpx.Response(503)
            return await asgi.handle_async_request(request)

        client = ModelClient("http://test", "test-only", 5, 0, httpx.MockTransport(handle))
        state = RealtimeState(database, None, settings, model_client=client)
        start = datetime(2013, 3, 1, tzinfo=UTC)
        try:
            for sequence in range(25):
                assert await state.process_event(event(sequence, start + timedelta(hours=sequence)))
            await state.prediction_task
            assert state.latest_observations()[0]["pm25"] == 44
            assert state.latest_forecasts() == []
            assert client.status == "down"
            async with database.sessions() as session:
                assert await session.scalar(select(func.count()).select_from(Observation)) == 25

            offline = False
            assert await state.process_event(event(25, start + timedelta(hours=25)))
            await state.prediction_task
            forecast = state.latest_forecasts()[0]
            assert forecast["source_sequence"] == 25
            assert forecast["model_version"] == app.state.model.model_version
            assert client.status == "up"
        finally:
            await client.http.aclose()
            await database.dispose()
