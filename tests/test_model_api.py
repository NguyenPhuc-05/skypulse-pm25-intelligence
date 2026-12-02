from datetime import UTC, datetime, timedelta

import httpx
import pandas as pd
import pytest
from pydantic import SecretStr

from model_service.config import ModelSettings
from model_service.features import MEASUREMENT_COLUMNS, build_latest_feature
from model_service.main import create_app
from model_service.spatial import SPATIAL_FEATURES, WIND_FEATURES
from model_service.stations import STATION_COORDINATES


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
            selected = set(schema["feature_columns"])
            direct = app.state.model.predict([build_latest_feature(
                frame, wind=bool(selected.intersection(WIND_FEATURES)),
                spatial=bool(selected.intersection(SPATIAL_FEATURES)),
            )])[0]
            assert forecast["predicted_pm25"] == pytest.approx(direct["prediction"])
            assert incomplete["status"] == "insufficient_history"
            oversized = {"windows": [
                {"station": "Dongsi", "observations": rows * 5},
            ]}
            assert (await client.post(path, json=oversized, headers=headers)).status_code == 413
            local_rows = [
                {
                    **row,
                    "source_datetime": (start + timedelta(hours=i + 8)).replace(tzinfo=None).isoformat(),
                }
                for i, row in enumerate(rows)
            ]
            response = await client.post(path, json={"windows": [
                {"station": station, "observations": local_rows} for station in STATION_COORDINATES
            ]}, headers=headers)
            assert response.status_code == 200
            forecasts = response.json()["forecasts"]
            assert len(forecasts) == 12
            assert all(item["status"] == "ok" for item in forecasts)
            assert all(item["observation_time"] == forecast["observation_time"] for item in forecasts)
