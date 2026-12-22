from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import jwt
import pytest
from pydantic import SecretStr

from forecast_app.config import Settings
from forecast_app.main import create_app


@pytest.mark.asyncio
async def test_health_and_protected_api(tmp_path: Path, jwt_secret: str):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'api.db'}",
        enable_consumer=False,
        allow_model_fallback=True,
        model_path=tmp_path / "missing-model.joblib",
        feature_columns_path=tmp_path / "missing-features.json",
        metrics_path=tmp_path / "missing-metrics.json",
        jwt_secret=SecretStr(jwt_secret),
        client_id="project-three-api",
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["fallback_active"] is True
            assert health.json()["database_connected"] is True
            assert health.json()["observation_source"]["host"] == "beijing-observation-simulator.onrender.com"
            assert (await client.get("/api/v1/forecasts/latest")).status_code == 401
            app.state.database.provision_profile = AsyncMock()
            for path in ("forecasts/latest", "observations/latest"):
                guest = await client.get(f"/api/v1/guest/{path}")
                assert guest.status_code == 200
                assert guest.json()["count"] == 0
            assert (await client.get("/api/v1/history")).status_code == 401
            assert (await client.post("/api/v1/profile/session")).status_code == 401
            app.state.database.provision_profile.assert_not_awaited()
            token = jwt.encode(
                {"sub": "7", "aud": "project-three-api"},
                jwt_secret,
                algorithm="HS256",
            )
            response = await client.get(
                "/api/v1/forecasts/latest",
                headers={"Authorization": f"Bearer {token}"},
            )
            headers = {"Authorization": f"Bearer {token}"}
            assert (await client.get("/api/v1/accuracy")).status_code == 401
            assert (await client.get("/api/v1/accuracy", headers=headers)).json()["count"] == 0
            assert (await client.get("/api/v1/stations")).status_code == 401
            assert len((await client.get("/api/v1/stations", headers=headers)).json()["stations"]) == 12
            assert (await client.get("/api/v1/replay", headers=headers)).json()["frames"] == []
            assert (await client.get("/api/v1/pca")).status_code == 401
            assert (await client.get("/api/v1/pca", headers=headers)).json()["points"] == []
            assert (await client.get("/api/v1/profile", headers=headers)).json()["id"] == "7"
            assert (await client.get("/api/v1/admin/overview")).status_code == 401
            assert (await client.get("/api/v1/admin/overview", headers=headers)).status_code == 403
            owner_token = jwt.encode(
                {"sub": "7", "aud": "project-three-api", "is_owner": True},
                jwt_secret,
                algorithm="HS256",
            )
            admin = await client.get(
                "/api/v1/admin/overview", headers={"Authorization": f"Bearer {owner_token}"}
            )
            assert admin.status_code == 200
            assert admin.json()["buffer_ready_stations"] == 0
        assert health.status_code == 200
        assert response.status_code == 200
        assert response.json()["count"] == 0


@pytest.mark.asyncio
async def test_health_reports_database_failure(tmp_path: Path, jwt_secret: str):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'health.db'}",
        enable_consumer=False,
        allow_model_fallback=True,
        model_path=tmp_path / "missing-model.joblib",
        feature_columns_path=tmp_path / "missing-features.json",
        metrics_path=tmp_path / "missing-metrics.json",
        jwt_secret=SecretStr(jwt_secret),
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        app.state.database.ping = AsyncMock(return_value=False)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            response = await client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["database_connected"] is False
