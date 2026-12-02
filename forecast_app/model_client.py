import time
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx


class ModelClient:
    def __init__(self, url: str, key: str, timeout: float, retries: int, transport=None):
        self.http = httpx.AsyncClient(
            base_url=url, headers={"X-API-Key": key}, timeout=timeout, transport=transport
        )
        self.url_host = urlsplit(url).hostname
        self.retries = retries
        self.status = "waking"
        self.latency_ms = None
        self.last_ok_at = None
        self.model_version = None
        self.last_error = None
        self._metadata = None
        self._metadata_expires = 0.0

    async def _get_json(self, method: str, path: str, **kwargs) -> dict:
        for attempt in range(self.retries + 1):
            started = time.monotonic()
            try:
                response = await self.http.request(method, path, **kwargs)
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict):
                    raise ValueError("Invalid model response")
            except (httpx.HTTPError, ValueError) as exc:
                self.status = "down"
                self.last_error = type(exc).__name__
                if attempt == self.retries or (
                    isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code < 500
                ):
                    raise
            else:
                self.latency_ms = round((time.monotonic() - started) * 1000, 1)
                self.last_ok_at = datetime.now(UTC)
                self.model_version = data.get("model_version") or self.model_version
                self.last_error = None
                self.status = "up"
                return data
        raise RuntimeError("Unreachable retry state")

    async def wake(self) -> None:
        try:
            data = await self._get_json("GET", "/health", timeout=60)
            if not data.get("model_loaded"):
                self.status = "waking"
        except (httpx.HTTPError, ValueError):
            pass

    async def metadata(self) -> dict:
        if self._metadata is None or time.monotonic() >= self._metadata_expires:
            self._metadata = await self._get_json("GET", "/api/v1/model")
            self._metadata_expires = time.monotonic() + 60
        return self._metadata

    async def forecast(self, windows: list[dict], request_id: str) -> dict:
        return await self._get_json(
            "POST", "/api/v1/forecast", json={"request_id": request_id, "horizon_hours": 1, "windows": windows}
        )

    def health(self) -> dict:
        return {
            "status": self.status,
            "url_host": self.url_host,
            "latency_ms": self.latency_ms,
            "last_ok_at": self.last_ok_at,
            "model_version": self.model_version,
        }
