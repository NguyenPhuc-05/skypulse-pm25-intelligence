from __future__ import annotations

import asyncio
import math
import random
import uuid
from collections import deque
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

STATIONS = [
    "Aotizhongxin",
    "Changping",
    "Dingling",
    "Dongsi",
    "Guanyuan",
    "Gucheng",
    "Huairou",
    "Nongzhanguan",
    "Shunyi",
    "Tiantan",
    "Wanliu",
    "Wanshouxigong",
]
session_id = str(uuid.uuid4())
events: deque[dict] = deque(maxlen=240)
clients: set[WebSocket] = set()
sequence = 0


def make_event(index: int) -> dict:
    source_time = datetime.now(UTC) - timedelta(hours=max(0, 30 - index))
    observations = []
    for station_index, station in enumerate(STATIONS):
        pm25 = max(
            3, 46 + station_index * 2 + 16 * math.sin((index + station_index) / 5) + random.uniform(-4, 4)
        )
        observations.append(
            {
                "station": station,
                "pm25": round(pm25, 2),
                "pm10": round(pm25 * 1.35, 2),
                "so2": 9,
                "no2": 28 + station_index,
                "co": 720 + station_index * 10,
                "o3": 42,
                "temperature": 18 + 4 * math.sin(index / 12),
                "pressure": 1013,
                "dew_point": 7,
                "rain": 0,
                "wind_speed": 2.3,
            }
        )
    return {
        "session_id": session_id,
        "sequence": index,
        "source_datetime": source_time.isoformat(),
        "observations": observations,
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global sequence
    for sequence in range(31):
        events.append(make_event(sequence))
    task = asyncio.create_task(publisher())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


app = FastAPI(title="SkyPulse Observation Simulator", lifespan=lifespan)


async def publisher() -> None:
    global sequence
    while True:
        await asyncio.sleep(2)
        sequence += 1
        event = make_event(sequence)
        events.append(event)
        stale = []
        for client in clients:
            try:
                await client.send_json(event)
            except Exception:
                stale.append(client)
        for client in stale:
            clients.discard(client)


@app.get("/api/v1/live")
def live():
    return {"events": list(events)}


@app.get("/health")
def health():
    return {
        "status": "ok",
        "session_id": session_id,
        "sequence": sequence,
        "stations": len(STATIONS),
    }


@app.get("/api/v1/live/latest")
def latest():
    return events[-1]


@app.websocket("/ws/v1/live")
async def websocket_live(socket: WebSocket):
    await socket.accept()
    clients.add(socket)
    try:
        while True:
            await socket.receive_text()
    except WebSocketDisconnect:
        clients.discard(socket)
