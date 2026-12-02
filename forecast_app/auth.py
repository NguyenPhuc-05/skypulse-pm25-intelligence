from __future__ import annotations

import hashlib
import time

import httpx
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

_REMOTE_USER_CACHE: dict[str, tuple[float, dict]] = {}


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


def _audience_matches(payload: dict, client_id: str) -> bool:
    audience = payload.get("aud")
    if isinstance(audience, str):
        return audience == client_id
    if isinstance(audience, list):
        return client_id in audience
    return False


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _verify_with_identity(token: str, settings: Settings) -> dict:
    cache_key = hashlib.sha256(token.encode("utf-8")).hexdigest()
    cached = _REMOTE_USER_CACHE.get(cache_key)
    now = time.monotonic()
    if cached and cached[0] > now:
        return cached[1]

    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
            response = await client.get(
                f"{settings.idp_api_url.rstrip('/')}/me",
                headers={"Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity SSO is temporarily unavailable.",
        ) from exc

    if response.status_code in (401, 403):
        raise _unauthorized("Token không hợp lệ hoặc đã hết hạn")
    if response.status_code >= 500:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity SSO is temporarily unavailable.",
        )
    if not response.is_success:
        raise _unauthorized("Identity SSO từ chối token")

    try:
        user = response.json()
        normalized = {
            "id": str(user["id"]),
            "email": user.get("email"),
            "is_owner": bool(user.get("is_owner", False)),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity SSO returned an invalid response.",
        ) from exc

    ttl = settings.identity_verification_cache_seconds
    if ttl:
        if len(_REMOTE_USER_CACHE) >= 1024:
            expired = [key for key, (expires, _) in _REMOTE_USER_CACHE.items() if expires <= now]
            for key in expired:
                _REMOTE_USER_CACHE.pop(key, None)
            if len(_REMOTE_USER_CACHE) >= 1024:
                _REMOTE_USER_CACHE.pop(next(iter(_REMOTE_USER_CACHE)))
        _REMOTE_USER_CACHE[cache_key] = (now + ttl, normalized)
    return normalized


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Security(security),
    settings: Settings = Depends(get_settings),
) -> dict:
    if credentials is None:
        raise _unauthorized("Yêu cầu đăng nhập")

    token = credentials.credentials
    if settings.verify_tokens_with_identity:
        try:
            unverified = jwt.decode(
                token,
                options={
                    "verify_signature": False,
                    "verify_exp": False,
                    "verify_aud": False,
                },
            )
        except jwt.PyJWTError as exc:
            raise _unauthorized("Token không hợp lệ") from exc
        if not _audience_matches(unverified, settings.client_id):
            raise _unauthorized(f"Token không dành cho {settings.client_id}")
        user = await _verify_with_identity(token, settings)
        return {**user, "aud": unverified.get("aud")}

    try:
        payload = jwt.decode(
            token,
            validate_secret(settings),
            algorithms=["HS256"],
            audience=settings.client_id,
        )
    except jwt.ExpiredSignatureError as exc:
        raise _unauthorized("Phiên đăng nhập đã hết hạn") from exc
    except jwt.InvalidAudienceError as exc:
        raise _unauthorized(f"Token không dành cho {settings.client_id}") from exc
    except jwt.PyJWTError as exc:
        raise _unauthorized("Token không hợp lệ") from exc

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
