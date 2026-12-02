from __future__ import annotations

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import SecretStr

from forecast_app.auth import get_current_user
from forecast_app.config import Settings


def credential(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


@pytest.mark.asyncio
async def test_valid_audience_is_accepted(jwt_secret: str):
    settings = Settings(jwt_secret=SecretStr(jwt_secret), client_id="project-three-api")
    token = jwt.encode(
        {"sub": "42", "email": "sky@example.com", "aud": "project-three-api"}, jwt_secret, algorithm="HS256"
    )
    user = await get_current_user(credential(token), settings)
    assert user["id"] == "42"


@pytest.mark.asyncio
async def test_wrong_audience_is_rejected(jwt_secret: str):
    settings = Settings(jwt_secret=SecretStr(jwt_secret), client_id="project-three-api")
    token = jwt.encode({"sub": "42", "aud": "project-two-api"}, jwt_secret, algorithm="HS256")
    with pytest.raises(HTTPException) as error:
        await get_current_user(credential(token), settings)
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_remote_identity_verification_preserves_audience(monkeypatch, jwt_secret: str):
    settings = Settings(
        jwt_secret=None,
        client_id="project-three-api",
        verify_tokens_with_identity=True,
    )
    token = jwt.encode(
        {"sub": "42", "aud": "project-three-api"},
        jwt_secret,
        algorithm="HS256",
    )

    async def verified_user(_token, _settings):
        return {"id": "42", "email": "sky@example.com", "is_owner": False}

    monkeypatch.setattr("forecast_app.auth._verify_with_identity", verified_user)
    user = await get_current_user(credential(token), settings)

    assert user == {
        "id": "42",
        "email": "sky@example.com",
        "is_owner": False,
        "aud": "project-three-api",
    }


@pytest.mark.asyncio
async def test_remote_identity_rejects_wrong_audience_before_network(monkeypatch, jwt_secret: str):
    settings = Settings(
        jwt_secret=None,
        client_id="project-three-api",
        verify_tokens_with_identity=True,
    )
    token = jwt.encode(
        {"sub": "42", "aud": "project-two-api"},
        jwt_secret,
        algorithm="HS256",
    )

    async def should_not_run(_token, _settings):
        raise AssertionError("Identity endpoint should not be called")

    monkeypatch.setattr("forecast_app.auth._verify_with_identity", should_not_run)
    with pytest.raises(HTTPException) as error:
        await get_current_user(credential(token), settings)

    assert error.value.status_code == 401
