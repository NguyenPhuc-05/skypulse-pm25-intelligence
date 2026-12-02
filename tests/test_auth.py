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


def test_valid_audience_is_accepted(jwt_secret: str):
    settings = Settings(jwt_secret=SecretStr(jwt_secret), client_id="project-three-api")
    token = jwt.encode(
        {"sub": "42", "email": "sky@example.com", "aud": "project-three-api"}, jwt_secret, algorithm="HS256"
    )
    user = get_current_user(credential(token), settings)
    assert user["id"] == "42"


def test_wrong_audience_is_rejected(jwt_secret: str):
    settings = Settings(jwt_secret=SecretStr(jwt_secret), client_id="project-three-api")
    token = jwt.encode({"sub": "42", "aud": "project-two-api"}, jwt_secret, algorithm="HS256")
    with pytest.raises(HTTPException) as error:
        get_current_user(credential(token), settings)
    assert error.value.status_code == 401
