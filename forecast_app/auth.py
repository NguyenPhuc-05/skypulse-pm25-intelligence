from __future__ import annotations

import hashlib

import jwt
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from forecast_app.config import Settings, get_settings

security = HTTPBearer(auto_error=False)

# Only digests are stored. These are known example values from the previous projects.
_PUBLIC_SECRET_DIGESTS = {
    "57dc58ab6a5430ed24e4790c53e8e116fcee101d28b7ae6e693a6b4e4f7d1e9f",
    "9fea218fda99ce46fc1c1eeab3665cdeaa6c5682c068b6455e3116bdd05d6d86",
}


def validate_secret(settings: Settings) -> str:
    if settings.jwt_secret is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity SSO is not configured.",
        )
    secret = settings.jwt_secret.get_secret_value().strip()
    if len(secret) < 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT_SECRET must contain at least 32 characters.",
        )
    if hashlib.sha256(secret.encode("utf-8")).hexdigest() in _PUBLIC_SECRET_DIGESTS:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JWT_SECRET is a publicly known example value.",
        )
    return secret


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Security(security),
    settings: Settings = Depends(get_settings),
) -> dict:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Yêu cầu đăng nhập",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(
            credentials.credentials,
            validate_secret(settings),
            algorithms=["HS256"],
            audience=settings.client_id,
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên đăng nhập đã hết hạn",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.InvalidAudienceError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token không dành cho {settings.client_id}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token không hợp lệ",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    subject = payload.get("sub")
    if not subject:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token thiếu subject",
        )
    return {
        "id": str(subject),
        "email": payload.get("email"),
        "is_owner": bool(payload.get("is_owner", False)),
        "aud": payload.get("aud"),
    }


def require_owner(user: dict = Depends(get_current_user)) -> dict:
    if not user.get("is_owner"):
        raise HTTPException(status_code=403, detail="Yêu cầu quyền chủ sở hữu")
    return user
