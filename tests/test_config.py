from __future__ import annotations

import pytest
from pydantic import SecretStr, ValidationError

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


def test_production_rejects_insecure_defaults():
    with pytest.raises(ValidationError, match="Invalid production configuration"):
        Settings(environment="production")


def test_production_rejects_custom_observation_source():
    with pytest.raises(ValidationError, match="shared observation source"):
        Settings(
            environment="production",
            database_url="postgresql://database.internal/app",
            idp_api_url="https://identity.example.com",
            verify_tokens_with_identity=True,
            allow_model_fallback=False,
            observation_service_host="simulator.onrender.com",
        )


def test_production_accepts_postgres_https_and_strict_model_loading():
    settings = Settings(
        environment="production",
        database_url="postgresql://user:password@database.internal/app",
        jwt_secret=SecretStr("production-secret-that-is-longer-than-32-characters"),
        idp_api_url="https://identity.example.com",
        allow_model_fallback=False,
        model_api_url="https://model.example.com",
        model_api_key=SecretStr("test-only"),
    )

    assert settings.is_production is True


def test_production_accepts_remote_identity_verification_without_shared_secret():
    settings = Settings(
        environment="production",
        database_url="postgresql://user:password@database.internal/app",
        jwt_secret=None,
        idp_api_url="https://identity.example.com",
        verify_tokens_with_identity=True,
        allow_model_fallback=False,
        model_api_url="https://model.example.com",
        model_api_key=SecretStr("test-only"),
    )

    assert settings.verify_tokens_with_identity is True
