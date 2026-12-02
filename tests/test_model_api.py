from datetime import UTC, datetime, timedelta

import httpx
import pandas as pd
import pytest
from pydantic import SecretStr

from model_service.config import ModelSettings
from model_service.features import MEASUREMENT_COLUMNS, build_latest_feature
from model_service.main import create_app


@pytest.mark.asyncio
async def test_model_api_matches_local_prediction():
    app = create_app(ModelSettings(model_api_key=SecretStr("example-for-test-only")))
    start = datetime(2013, 3, 7, tzinfo=UTC)
    rows = [
        {
            **dict.fromkeys(MEASUREMENT_COLUMNS, 15.0 + i),
            "source_datetime": (start + timedelta(hours=i)).isoformat(),
        }
        for i in range(25)
    ]
    body = {"windows": [
        {"station": "Dongsi", "observations": rows},
        {"station": "Gucheng", "observations": rows[:12]},
    ]}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/health")).json()["model_loaded"] is True
            assert (await client.get("/api/v1/model")).status_code == 200
            schema = (await client.get("/api/v1/features/schema")).json()
            assert schema["feature_columns"] == app.state.model.feature_columns
            path = "/api/v1/forecast"
            assert (await client.post(path, json=body)).status_code == 401
            assert (await client.post(path, json=body, headers={"X-API-Key": "wrong"})).status_code == 401
            headers = {"X-API-Key": "example-for-test-only"}
            assert (await client.post(path, json={"windows": []}, headers=headers)).status_code == 422
            response = await client.post(path, json=body, headers=headers)
            assert response.status_code == 200
            forecast, incomplete = response.json()["forecasts"]
            frame = pd.DataFrame(rows).assign(station="Dongsi")
            direct = app.state.model.predict([build_latest_feature(frame)])[0]
            assert forecast["predicted_pm25"] == pytest.approx(direct["prediction"])
            assert incomplete["status"] == "insufficient_history"
