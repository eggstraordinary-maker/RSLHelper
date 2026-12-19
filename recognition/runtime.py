"""Local MViT WebSocket profile. The client sends 32 already sampled JPEGs."""

import asyncio
from collections.abc import AsyncIterator
import os
from pathlib import Path
from time import perf_counter

import cv2
from fastapi import WebSocket
import numpy as np
from PIL import Image

from recognition.demo.app import create_app, receive
from recognition.mvit import FRAMES, MViT, Prediction, VERSION, preprocess

INFERENCE_TIMEOUT = 20


class MViTEngine:
    protocol = "mvit-dev-1"

    def __init__(self, path: Path, labels: Path, threshold: str):
        self.path = path
        self.labels = labels
        self.threshold_setting = threshold
        self.model: MViT | None = None
        self.worker: asyncio.Future | None = None

    @property
    def ready(self) -> bool:
        return self.model is not None

    async def start(self) -> None:
        self.model = None
        try:
            self.threshold = float(self.threshold_setting)
            if not 0 < self.threshold <= 1:
                return
            cv2.setNumThreads(1)
            self.model = await asyncio.to_thread(MViT, self.path, self.labels)
        except Exception:
            # Loading a corrupt model must not expose paths or enable the stub.
            self.model = None

    def _finished(self, worker: asyncio.Future):
        # A late failure must not retain an exception traceback with the input tensor.
        if self.worker is worker:
            self.worker = None
        if not worker.cancelled() and worker.exception() is not None:
            self.model = None

    async def _infer(self, socket: WebSocket, frames: list[np.ndarray]) -> Prediction | None:
        if self.model is None:
            await socket.close(1013, "model_unavailable")
            return None
        if self.worker is not None:
            await socket.close(1013, "inference_busy")
            return None
        # No await between checking capacity and reserving the only inference slot.
        # A timeout drops the reply. The slot stays occupied until native code exits.
        worker = asyncio.get_running_loop().run_in_executor(None, self.model.predict, frames)
        self.worker = worker
        worker.add_done_callback(self._finished)
        incoming = asyncio.create_task(receive(socket))
        try:
            done, _ = await asyncio.wait(
                {incoming, worker}, timeout=INFERENCE_TIMEOUT, return_when=asyncio.FIRST_COMPLETED,
            )
            if incoming in done:
                incoming.result()  # Propagate disconnect to the shared session cleanup.
                await socket.close(1013, "inference_pending")
                return None
            if worker not in done:
                await socket.close(1013, "inference_timeout")
                return None
            try:
                return worker.result()
            except Exception:
                self.model = None
                await socket.close(1013, "inference_failed")
                return None
        finally:
            incoming.cancel()
            await asyncio.gather(incoming, return_exceptions=True)

    async def stream(self, websocket: WebSocket, session_id: str, images: AsyncIterator[Image.Image]) -> None:
        if self.model is None:
            await websocket.close(1013, "model_unavailable")
            return
        labels = self.model.labels
        frames = []
        sequence = 0
        envelope = {"protocol_version": self.protocol, "session_id": session_id, "model_version": VERSION}
        try:
            async for image in images:
                frames.append(await asyncio.to_thread(preprocess, np.asarray(image)))
                sequence += 1
                if len(frames) < FRAMES:
                    await websocket.send_json({
                        **envelope, "type": "progress", "sequence": sequence,
                        "received": len(frames), "required": FRAMES,
                    })
                    continue
                started = perf_counter()
                # Detach the submitted window from mutable per-session state.
                window, frames = frames, []
                result = await self._infer(websocket, window)
                del window
                if result is None:
                    return
                status = result.status(self.threshold)
                recognized = status == "recognized"
                await websocket.send_json({
                    **envelope, "type": "result", "sequence": sequence,
                    "status": status, "confidence": result.score,
                    "class_id": result.index if recognized else None,
                    "label": labels[result.index] if recognized else None,
                    "inference_ms": round((perf_counter() - started) * 1000),
                })
        finally:
            frames.clear()


app = create_app(
    os.getenv("RSL_RECOGNITION_MODE", ""),
    os.getenv("RECOGNITION_DEMO_KEY", ""),
    os.getenv("RECOGNITION_DEMO_BACKEND_URL", ""),
    engine=MViTEngine(Path("/model/mvit.onnx"), Path("/model/classes.txt"),
                      os.getenv("RSL_MVIT_THRESHOLD", "")),
)
