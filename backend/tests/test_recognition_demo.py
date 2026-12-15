from secrets import token_urlsafe

import pytest
from pydantic import SecretStr

from app.routers import recognition
from app.services import recognition_demo
from app.services.recognition_demo import DemoTickets
import test_media

api = test_media.api
media_api = test_media.media_api


@pytest.fixture
def demo_key(monkeypatch):
    key = token_urlsafe(32)
    monkeypatch.setattr(recognition.settings, "recognition_demo_enabled", True)
    monkeypatch.setattr(recognition.settings, "recognition_demo_key", SecretStr(key))
    monkeypatch.setattr(recognition, "demo_tickets", DemoTickets())
    return key


def test_demo_is_disabled_in_the_default_app(media_api):
    client, _, _, _, headers = media_api
    assert client.post("/recognition/demo/tickets", headers=headers).status_code == 404
    assert client.get("/recognition/status").json()["available"] is False


def test_demo_requires_session_and_service_credentials_and_consumes_ticket(media_api, demo_key):
    client, _, _, _, headers = media_api
    assert client.post("/recognition/demo/tickets").status_code == 401
    issued = client.post("/recognition/demo/tickets", headers=headers)
    assert issued.status_code == 200
    assert issued.headers["cache-control"] == "no-store"
    payload = issued.json()
    assert (payload["protocol_version"], payload["expires_in"]) == ("demo-1", 60)
    body = {"ticket": payload["ticket"]}
    route = "/recognition/demo/redeem"
    assert client.post(route, json=body, headers=headers).status_code == 403
    service = {"X-Recognition-Demo-Key": demo_key}
    redeemed = client.post(route, json=body, headers=service)
    assert redeemed.status_code == 200
    assert redeemed.headers["cache-control"] == "no-store"
    assert set(redeemed.json()) == {"subject"}
    assert len(redeemed.json()["subject"]) == 64
    assert client.post(route, json=body, headers=service).status_code == 401


def test_pending_ticket_is_replaced_and_expires(monkeypatch):
    store = DemoTickets()
    monkeypatch.setattr(recognition_demo, "monotonic", lambda: 100.0)
    key = token_urlsafe(32)
    first = store.issue("test-account", key)
    second = store.issue("test-account", key)
    assert store.redeem(first) is None
    monkeypatch.setattr(recognition_demo, "monotonic", lambda: 160.0)
    assert store.redeem(second) is None
