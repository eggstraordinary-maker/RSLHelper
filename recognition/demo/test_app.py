from io import BytesIO
from secrets import token_urlsafe
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

from app import ALLOWED_ORIGINS, MAX_FRAME_BYTES, PROTOCOL, create_app

ORIGIN = "http://localhost:5173"


def jpeg(width=32, height=24):
    with BytesIO() as data:
        Image.new("RGB", (width, height), "blue").save(data, "JPEG")
        return data.getvalue()


class DemoServerTests(unittest.TestCase):
    def setUp(self):
        self.key = token_urlsafe(32)
        self.ticket = token_urlsafe(32)
        self.app = create_app("demo", self.key, "http://backend")
        self.redeem = self.enterContext(patch("app.redeem_ticket", new_callable=AsyncMock))
        self.redeem.return_value = "a" * 64

    def auth(self, socket):
        socket.send_json({"type": "auth", "protocol_version": PROTOCOL, "ticket": self.ticket})
        ready = socket.receive_json()
        self.assertEqual(ready["type"], "ready")
        return ready["session_id"]

    def test_default_and_foreign_origin_never_accept_a_connection(self):
        self.assertIn(ORIGIN, ALLOWED_ORIGINS)
        with TestClient(create_app("", self.key, "http://backend")) as production:
            self.assertEqual(production.get("/ready").status_code, 503)
            with self.assertRaises(WebSocketDisconnect):
                with production.websocket_connect("/recognize", headers={"Origin": ORIGIN}):
                    self.fail("Disabled demo accepted a connection")
        with TestClient(self.app) as client:
            with self.assertRaises(WebSocketDisconnect):
                with client.websocket_connect("/recognize", headers={"Origin": "https://example.test"}):
                    self.fail("Accepted a foreign origin")
        self.redeem.assert_not_awaited()

    def test_socket_requires_auth_and_rejects_reuse(self):
        with TestClient(self.app) as client:
            with client.websocket_connect("/recognize", headers={"Origin": ORIGIN}) as socket:
                socket.send_bytes(jpeg())
                with self.assertRaises(WebSocketDisconnect) as error:
                    socket.receive_json()
                self.assertEqual(error.exception.code, 1008)
            self.redeem.assert_not_awaited()
            self.redeem.side_effect = ["a" * 64, None]
            with client.websocket_connect("/recognize", headers={"Origin": ORIGIN}) as socket:
                self.auth(socket)
            with client.websocket_connect("/recognize", headers={"Origin": ORIGIN}) as socket:
                socket.send_json({"type": "auth", "protocol_version": PROTOCOL, "ticket": self.ticket})
                with self.assertRaises(WebSocketDisconnect) as error:
                    socket.receive_json()
                self.assertEqual(error.exception.code, 1008)

    def test_valid_jpeg_returns_a_labelled_result_and_disconnect_releases_session(self):
        with TestClient(self.app) as client:
            self.assertEqual(client.get("/ready").status_code, 200)
            with client.websocket_connect("/recognize", headers={"Origin": ORIGIN}) as socket:
                session = self.auth(socket)
                socket.send_bytes(jpeg())
                self.assertEqual(socket.receive_json(), {
                    "type": "result", "protocol_version": PROTOCOL, "session_id": session,
                    "sequence": 1, "label": "demo", "model_version": "dev-stub",
                })
                with client.websocket_connect("/recognize", headers={"Origin": ORIGIN}) as duplicate:
                    duplicate.send_json({"type": "auth", "protocol_version": PROTOCOL, "ticket": self.ticket})
                    with self.assertRaises(WebSocketDisconnect) as error:
                        duplicate.receive_json()
                    self.assertEqual(error.exception.code, 1013)
            with client.websocket_connect("/recognize", headers={"Origin": ORIGIN}) as socket:
                self.assertNotEqual(self.auth(socket), session)

    def test_invalid_images_are_rejected_after_auth(self):
        fixtures = [(b"\xff\xd8invalid\xff\xd9", 1003), (jpeg(641), 1003), (b"x" * (MAX_FRAME_BYTES + 1), 1009)]
        for frame, expected_code in fixtures:
            with self.subTest(expected_code=expected_code):
                with TestClient(self.app) as client:
                    with client.websocket_connect("/recognize", headers={"Origin": ORIGIN}) as socket:
                        self.auth(socket)
                        socket.send_bytes(frame)
                        with self.assertRaises(WebSocketDisconnect) as error:
                            socket.receive_json()
                        self.assertEqual(error.exception.code, expected_code)

    def test_idle_socket_and_fast_frames_release_capacity(self):
        headers = {"Origin": ORIGIN}
        with TestClient(self.app) as client:
            with patch("app.IDLE_TIMEOUT_SECONDS", 0.05):
                with client.websocket_connect("/recognize", headers=headers) as socket:
                    self.auth(socket)
                    with self.assertRaises(WebSocketDisconnect) as error:
                        socket.receive_json()
                    self.assertEqual(error.exception.reason, "timeout")
            with patch("app.monotonic", return_value=100.0):
                with client.websocket_connect("/recognize", headers=headers) as socket:
                    self.auth(socket)
                    socket.send_bytes(jpeg())
                    self.assertEqual(socket.receive_json()["sequence"], 1)
                    socket.send_bytes(jpeg())
                    with self.assertRaises(WebSocketDisconnect) as error:
                        socket.receive_json()
                    self.assertEqual(error.exception.reason, "frame_rate")
