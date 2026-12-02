from __future__ import annotations

import asyncio
import json
import logging

import httpx
import websockets
from websockets.exceptions import WebSocketException

from forecast_app.config import Settings
from forecast_app.state import RealtimeState

logger = logging.getLogger(__name__)


async def _process_http_payload(state: RealtimeState, payload: object) -> None:
    if isinstance(payload, list):
        for event in payload:
            if isinstance(event, dict):
                await state.process_event(event)
        return
    if not isinstance(payload, dict):
        return
    events = payload.get("events")
    if isinstance(events, list):
        for event in events:
            if isinstance(event, dict):
                await state.process_event(event)
    elif payload.get("observations") or payload.get("data"):
        await state.process_event(payload)


async def backfill(state: RealtimeState, settings: Settings) -> None:
    base = settings.effective_observation_http_url
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        for path in ("/api/v1/live/events", "/api/v1/live", "/api/v1/live/latest"):
            try:
                response = await client.get(base + path)
                response.raise_for_status()
                await _process_http_payload(state, response.json())
                return
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Backfill endpoint %s failed: %s", path, exc)


async def consume_once(state: RealtimeState, settings: Settings) -> None:
    await state.mark_consumer("backfilling", connected=False)
    await backfill(state, settings)
    await state.mark_consumer("connecting", connected=False)
    async with websockets.connect(
        settings.effective_observation_ws_url,
        open_timeout=30,
        ping_interval=20,
        ping_timeout=20,
        max_size=2**20,
    ) as socket:
        await state.mark_consumer("streaming", connected=True)
        async for message in socket:
            payload = json.loads(message)
            if isinstance(payload, dict):
                await state.process_event(payload)


async def consume_forever(state: RealtimeState, settings: Settings) -> None:
    delay = 1
    while True:
        try:
            await consume_once(state, settings)
            delay = 1
        except asyncio.CancelledError:
            await state.mark_consumer("stopped", connected=False)
            raise
        except Exception as exc:  # Consumer must recover from network/schema errors.
            if isinstance(exc, (OSError, TimeoutError, WebSocketException)):
                logger.warning(
                    "Observation source disconnected (%s); retrying in %ss",
                    type(exc).__name__,
                    delay,
                )
            else:
                logger.exception("Observation consumer failed")
            await state.mark_consumer(
                "reconnecting",
                connected=False,
                error=f"{type(exc).__name__}: {exc}",
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, settings.consumer_backoff_max_seconds)
