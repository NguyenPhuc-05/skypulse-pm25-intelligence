from __future__ import annotations

from forecast_app.config import Settings


def test_observation_service_host_builds_public_http_and_websocket_urls():
    settings = Settings(observation_service_host="simulator.onrender.com/")

    assert settings.effective_observation_http_url == "https://simulator.onrender.com"
    assert settings.effective_observation_ws_url == "wss://simulator.onrender.com/ws/v1/live"


def test_explicit_observation_urls_remain_available_for_local_development():
    settings = Settings(
        observation_http_url="http://127.0.0.1:8000/",
        observation_ws_url="ws://127.0.0.1:8000/ws/v1/live",
    )

    assert settings.effective_observation_http_url == "http://127.0.0.1:8000"
    assert settings.effective_observation_ws_url == "ws://127.0.0.1:8000/ws/v1/live"
