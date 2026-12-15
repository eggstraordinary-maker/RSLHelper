"""Loopback development service for testing the frame transport."""

import asyncio
from contextlib import asynccontextmanager
from io import BytesIO
import os
import re
from time import monotonic
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
import httpx
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError

PROTOCOL = "demo-1"
MAX_FRAME_BYTES = 256 * 1024
MAX_FRAME_WIDTH = 640
MAX_FRAME_HEIGHT = 480
FRAME_INTERVAL_SECONDS = 0.2
AUTH_TIMEOUT_SECONDS = 5
IDLE_TIMEOUT_SECONDS = 30
SESSION_TIMEOUT_SECONDS = 600
MAX_CONNECTIONS = 8
ALLOWED_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}


class AuthMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["auth"]
    protocol_version: Literal["demo-1"]
    ticket: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


def decode_frame(data: bytes) -> bool:
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return False
    try:
        with Image.open(BytesIO(data), formats=["JPEG"]) as image:
            if not (1 <= image.width <= MAX_FRAME_WIDTH and 1 <= image.height <= MAX_FRAME_HEIGHT):
                return False
            image.load()
    except (OSError, ValueError, Image.DecompressionBombError):
        return False
    return True


async def receive(websocket: WebSocket) -> dict:
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message["code"])
    return message


async def redeem_ticket(
    client: httpx.AsyncClient, backend_url: str, key: str, ticket: str,
) -> str | None:
    try:
        response = await client.post(
            f"{backend_url}/recognition/demo/redeem",
            headers={"X-Recognition-Demo-Key": key},
            json={"ticket": ticket},
        )
        response.raise_for_status()
        subject = response.json().get("subject")
    except (httpx.HTTPError, AttributeError, ValueError):
        return None
    return subject if isinstance(subject, str) and re.fullmatch(r"[a-f0-9]{64}", subject) else None


async def stream_frames(websocket: WebSocket, session_id: str) -> None:
    last_frame = -float("inf")
    sequence = 0
    while True:
        message = await asyncio.wait_for(receive(websocket), IDLE_TIMEOUT_SECONDS)
        frame = message.get("bytes")
        if frame is None:
            await websocket.close(1003, "expected_jpeg")
            return
        if len(frame) > MAX_FRAME_BYTES:
            await websocket.close(1009, "frame_too_large")
            return
        now = monotonic()
        if now - last_frame < FRAME_INTERVAL_SECONDS:
            await websocket.close(1008, "frame_rate")
            return
        last_frame = now
        if not await asyncio.to_thread(decode_frame, frame):
            await websocket.close(1003, "invalid_jpeg")
            return
        sequence += 1
        await websocket.send_json({
            "type": "result", "protocol_version": PROTOCOL, "session_id": session_id,
            "sequence": sequence, "label": "demo", "model_version": "dev-stub",
        })


def create_app(mode: str, key: str, backend_url: str) -> FastAPI:
    enabled = mode == "demo" and len(key) >= 32 and bool(backend_url)
    active_subjects: set[str] = set()
    connections = 0

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            app.state.client = client
            yield

    app = FastAPI(lifespan=lifespan)

    @app.get("/ready")
    async def ready():
        if not enabled:
            raise HTTPException(503, "Recognition demo unavailable")
        return {"mode": "demo", "protocol_version": PROTOCOL}

    @app.websocket("/recognize")
    async def recognize(websocket: WebSocket):
        nonlocal connections
        if not enabled or websocket.headers.get("origin") not in ALLOWED_ORIGINS:
            await websocket.close(1008, "unavailable")
            return
        if connections >= MAX_CONNECTIONS:
            await websocket.close(1013, "connection_limit")
            return
        connections += 1
        admitted_subject = None
        try:
            await websocket.accept()
            message = await asyncio.wait_for(receive(websocket), AUTH_TIMEOUT_SECONDS)
            text = message.get("text")
            if text is None or len(text) > 256:
                await websocket.close(1008, "authentication_required")
                return
            try:
                auth = AuthMessage.model_validate_json(text)
            except ValidationError:
                await websocket.close(1008, "authentication_required")
                return
            subject = await redeem_ticket(app.state.client, backend_url, key, auth.ticket)
            if subject is None:
                await websocket.close(1008, "ticket_rejected")
                return
            if subject in active_subjects:
                await websocket.close(1013, "session_limit")
                return
            active_subjects.add(subject)
            admitted_subject = subject
            session_id = str(uuid4())
            await websocket.send_json({
                "type": "ready", "protocol_version": PROTOCOL, "session_id": session_id,
            })
            async with asyncio.timeout(SESSION_TIMEOUT_SECONDS):
                await stream_frames(websocket, session_id)
        except TimeoutError:
            await websocket.close(1008, "timeout")
        except WebSocketDisconnect:
            pass
        finally:
            if admitted_subject is not None:
                active_subjects.discard(admitted_subject)
            connections -= 1

    return app


app = create_app(
    os.getenv("RSL_RECOGNITION_MODE", ""),
    os.getenv("RECOGNITION_DEMO_KEY", ""),
    os.getenv("RECOGNITION_DEMO_BACKEND_URL", ""),
)
