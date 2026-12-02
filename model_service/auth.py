from secrets import compare_digest
from typing import Annotated

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

api_key = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_model_key(request: Request, supplied: Annotated[str | None, Security(api_key)]) -> None:
    configured = request.app.state.settings.model_api_key
    expected = configured.get_secret_value() if configured else ""
    if not expected or not supplied or not compare_digest(expected.encode(), supplied.encode()):
        raise HTTPException(status_code=401, detail="Khóa API mô hình không hợp lệ")
