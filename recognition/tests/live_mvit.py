"""Opt-in smoke test inside the isolated e2e Compose network, using only Mailpit."""

import hashlib
from html import unescape
import json
from pathlib import Path
import re
import secrets
from time import sleep

import cv2
import httpx
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

from recognition.mvit import FRAMES, VERSION, WINDOW

CLIP = Path("/data/71bd152c-fec9-4252-9862-5c07cbf73f66.mp4")


def issue_ticket():
    name = "test_" + secrets.token_hex(8)
    email = f"{name}@example.com"
    password = secrets.token_urlsafe(24) + "Aa1"
    with httpx.Client(base_url="http://e2e-backend:8000", trust_env=False, timeout=10) as api:
        api.post("/auth/register", json={
            "username": name, "email": email, "password": password,
        }).raise_for_status()
        with httpx.Client(base_url="http://mailpit-tests:8025/api/v1/", trust_env=False) as mail:
            for _ in range(20):
                messages = mail.get("messages").raise_for_status().json()["messages"]
                message = next((m for m in messages if any(t["Address"] == email for t in m["To"])), None)
                if message:
                    break
                sleep(0.25)
            else:
                raise RuntimeError("Missing local verification mail")
            html = mail.get("message/" + message["ID"]).raise_for_status().json()["HTML"]
            match = re.search(r"/verify-email#([A-Za-z0-9_-]+)", unescape(html))
            if not match:
                raise RuntimeError("Missing verification link")
            api.post("/auth/verify-email", json={"token": match[1]}).raise_for_status()
        token = api.post("/auth/login", data={
            "username": email, "password": password,
        }).raise_for_status().json()["access_token"]
        return api.post("/recognition/demo/tickets", headers={
            "Authorization": "Bearer " + token,
        }).raise_for_status().json()["ticket"]


def packets():
    capture = cv2.VideoCapture(str(CLIP))
    try:
        for i in range(WINDOW):
            ok, frame = capture.read()
            if not ok:
                raise RuntimeError("Expected the complete family clip")
            if i % 2:
                h, w = frame.shape[:2]
                scale = min(1, 640 / w, 480 / h)
                if scale < 1:
                    frame = cv2.resize(frame, (round(w * scale), round(h * scale)))
                ok, data = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
                if not ok:
                    raise RuntimeError("JPEG encoding failed")
                yield data.tobytes()
    finally:
        capture.release()


def main():
    if hashlib.sha256(CLIP.read_bytes()).hexdigest() != (
        "25385b0d04657c33ac565c37fb1089a5355af8096fdcec9ec6442a667da54a94"
    ):
        raise ValueError("Unexpected Slovo reference file")
    service = "recognition-mvit:8081"
    with httpx.Client(trust_env=False) as client:
        ready = client.get(f"http://{service}/ready").raise_for_status().json()
    assert ready == {"mode": "mvit-dev", "protocol_version": "mvit-dev-1"}
    auth = json.dumps({"type": "auth", "protocol_version": ready["protocol_version"],
                       "ticket": issue_ticket()})

    def connection():
        return connect(f"ws://{service}/recognize", origin="http://localhost:5173",
                       compression=None, proxy=None, open_timeout=5)

    with connection() as ws:
        ws.send(auth)
        hello = json.loads(ws.recv(timeout=5))
        assert hello["type"] == "ready"
        for n, packet in enumerate(packets(), 1):
            ws.send(packet)
            reply = json.loads(ws.recv(timeout=25))
            assert reply["sequence"] == n and reply["session_id"] == hello["session_id"]
            assert reply["model_version"] == VERSION
            if n < FRAMES:
                assert reply["type"] == "progress" and reply["received"] == n
                sleep(0.22)
        assert reply["type"] == "result" and reply["status"] == "recognized"
        assert reply["class_id"] == 516 and reply["label"] == "семья"
        print(reply["label"], reply["class_id"], reply["inference_ms"], "ms")
    with connection() as ws:
        ws.send(auth)
        try:
            ws.recv(timeout=5)
        except ConnectionClosed as closed:
            assert closed.rcvd and closed.rcvd.code == 1008 and closed.rcvd.reason == "ticket_rejected"
        else:
            raise AssertionError("Reused ticket accepted")
    print("Local email, login, ticket, WebSocket inference and ticket replay check passed")


if __name__ == "__main__":
    main()
