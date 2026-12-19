import asyncio
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

from recognition.demo.app import create_app
from recognition.mvit import FRAMES, Prediction
from recognition.runtime import MViTEngine

HEADERS = {"Origin": "http://localhost:5173"}


def jpeg():
    data = BytesIO()
    Image.new("RGB", (40, 30), "red").save(data, "JPEG")
    return data.getvalue()


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.engine = MViTEngine(Path("absent"), Path("missing"), "0.35")
        self.key = token_urlsafe(32)
        self.app = create_app("mvit-dev", self.key, "http://backend", engine=self.engine)
        self.auth = self.enterContext(patch("recognition.demo.app.redeem_ticket", new_callable=AsyncMock))
        self.auth.return_value = "b" * 64
        self.enterContext(patch("recognition.demo.app.FRAME_INTERVAL_SECONDS", 0))

    def connect(self, client, stack=None):
        enter = stack.enter_context if stack else self.enterContext
        socket = enter(client.websocket_connect("/recognize", headers=HEADERS))
        socket.send_json({"type": "auth", "protocol_version": self.engine.protocol,
                          "ticket": token_urlsafe(32)})
        self.assertEqual(socket.receive_json()["type"], "ready")
        return socket

    def fake_model(self):
        constructor = self.enterContext(patch("recognition.runtime.MViT"))
        model = constructor.return_value
        model.labels = {516: "семья"}
        return model

    def test_missing_model_bad_config_and_disabled_profile_fail_closed(self):
        with TestClient(self.app) as client:
            self.assertEqual(client.get("/ready").status_code, 503)
            with self.assertRaises(WebSocketDisconnect):
                with client.websocket_connect("/recognize", headers=HEADERS):
                    self.fail("Model unavailable")
        self.fake_model()
        for setting in ["nan", "0", "1.1", ""]:
            self.engine.threshold_setting = setting
            with TestClient(self.app) as client:
                self.assertEqual(client.get("/ready").status_code, 503)
        self.engine.threshold_setting = "0.35"
        with TestClient(create_app("demo", self.key, "http://backend", engine=self.engine)) as client:
            self.assertEqual(client.get("/ready").status_code, 503)

    def test_progress_disconnect_and_window_reset(self):
        model = self.fake_model()
        model.predict.side_effect = [Prediction(i, score, (i,)) for i, score in
                                     [(516, 0.8), (516, 0.1), (1000, 0.93)]]
        client = self.enterContext(TestClient(self.app))
        self.assertEqual(client.get("/ready").json()["protocol_version"], self.engine.protocol)
        with ExitStack() as stack:
            first = self.connect(client, stack)
            first.send_bytes(jpeg())
            self.assertEqual(first.receive_json()["received"], 1)
        socket = self.connect(client)
        for i, status in enumerate(("recognized", "unknown", "no_event")):
            for n in range(1, FRAMES + 1):
                socket.send_bytes(jpeg())
                result = socket.receive_json()
                self.assertEqual(result["sequence"], FRAMES * i + n)
                if n < FRAMES:
                    self.assertEqual(result["received"], n)
                    self.assertNotIn("label", result)
            self.assertEqual(result["status"], status)
            self.assertEqual(result["label"], "семья" if i == 0 else None)
            self.assertEqual(result["class_id"], 516 if i == 0 else None)
        self.assertEqual(model.predict.call_count, 3)

    def test_wrong_protocol_and_bad_jpeg(self):
        model = self.fake_model()
        client = self.enterContext(TestClient(self.app))
        with client.websocket_connect("/recognize", headers=HEADERS) as socket:
            socket.send_json({"type": "auth", "protocol_version": "demo-1",
                              "ticket": token_urlsafe(32)})
            with self.assertRaises(WebSocketDisconnect) as error:
                socket.receive_json()
            self.assertEqual(error.exception.reason, "protocol_mismatch")
        self.auth.assert_not_awaited()
        socket = self.connect(client)
        socket.send_bytes(b"bad")
        with self.assertRaises(WebSocketDisconnect) as error:
            socket.receive_json()
        self.assertEqual(error.exception.code, 1003)
        model.predict.assert_not_called()


class CapacityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine = MViTEngine(Path("test"), Path("unused"), "0.35")
        self.engine.model = Mock()
        self.release = threading.Event()
        self.engine.model.predict.side_effect = lambda _: self.release.wait(2)
        self.socket = AsyncMock()
        self.socket.receive.side_effect = asyncio.Event().wait

    async def test_timeout_keeps_capacity_reserved_until_worker_exits(self):
        try:
            with patch("recognition.runtime.INFERENCE_TIMEOUT", 0.04):
                await self.engine._infer(self.socket, [])
            self.socket.close.assert_awaited_once_with(1013, "inference_timeout")
            await self.engine._infer(self.socket, [])
            self.socket.close.assert_awaited_with(1013, "inference_busy")
            self.engine.model.predict.assert_called_once()
        finally:
            self.release.set()
        await self.engine.worker
        self.assertIsNone(self.engine.worker)

    async def test_excess_frame_and_disconnect_while_busy_drop_late_reply(self):
        for message in ({"type": "websocket.receive"}, {"type": "websocket.disconnect", "code": 1000}):
            self.release.clear()
            self.socket.receive.side_effect = None
            self.socket.receive.return_value = message
            try:
                if message["type"] == "websocket.receive":
                    await self.engine._infer(self.socket, [])
                    self.socket.close.assert_awaited_with(1013, "inference_pending")
                else:
                    with self.assertRaises(WebSocketDisconnect):
                        await self.engine._infer(self.socket, [])
                self.socket.send_json.assert_not_called()
            finally:
                self.release.set()
            await self.engine.worker

    async def test_model_failure_removes_readiness(self):
        self.engine.model.predict.side_effect = RuntimeError("private")
        await self.engine._infer(self.socket, [])
        self.socket.close.assert_awaited_once_with(1013, "inference_failed")
        self.assertFalse(self.engine.ready)
