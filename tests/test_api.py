from __future__ import annotations

from pathlib import Path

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
            assert (await client.get("/api/v1/forecasts/latest")).status_code == 401
            token = jwt.encode(
                {"sub": "7", "aud": "project-three-api"},
                jwt_secret,
                algorithm="HS256",
            )
            response = await client.get(
                "/api/v1/forecasts/latest",
                headers={"Authorization": f"Bearer {token}"},
            )
        assert health.status_code == 200
        assert response.status_code == 200
        assert response.json()["count"] == 0
