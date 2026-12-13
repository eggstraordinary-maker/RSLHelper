"""HTTP, filtering, anonymization, retention purge and CLI checks for admin audit."""

from datetime import datetime, timedelta, timezone
import json
import re
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth, models
from app.modules.audit.dto import AuditPurgeResult
from app.modules.audit.errors import InvalidAuditFilterError
from media_fixture import tiny_mp4_bytes
from scripts import purge_audit_events as purge_cli
import test_media

api = test_media.api
media_api = test_media.media_api

SENSITIVE_SOURCE = "Private camera recording from studio"
SENSITIVE_CONSENT = "Signed consent form #8841"
SENSITIVE_NOTE = "Moderation note with sensitive details"


def _token_headers(user: models.User) -> dict[str, str]:
    return {"Authorization": "Bearer " + auth.create_access_token({"sub": user.public_id})}


def _seed_user(engine, *, username: str, verified: bool = True, active: bool = True, role: str = "user") -> models.User:
    with Session(engine) as db:
        user = models.User(
            email=f"{username}@example.com",
            username=username,
            hashed_password="unused-in-token-fixture",
            is_verified=verified,
            is_active=active,
            role=role,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user


def test_audit_endpoints_enforce_admin_access_and_no_store_headers(media_api):
    client, engine, _, admin_headers, user_headers = media_api
    unverified = _seed_user(engine, username="audit_unverified", verified=False, active=True)
    inactive = _seed_user(engine, username="audit_inactive", verified=True, active=False)

    for path in ("/admin/audit", "/admin/audit/export"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=_token_headers(unverified)).status_code == 400
        assert client.get(path, headers=_token_headers(inactive)).status_code == 400
        assert client.get(path, headers=user_headers).status_code == 403
        ok = client.get(path, headers=admin_headers)
        assert ok.status_code == 200
        assert ok.headers.get("Cache-Control") == "no-store"

    exported = client.get("/admin/audit/export", headers=admin_headers)
    assert 'filename="diagnostics-export.json"' in exported.headers.get("Content-Disposition", "")
    body = exported.json()
    assert body["schema_version"] == "1.0"
    assert body["retention_days"] == 30
    assert body["items"] == []


def test_catalog_lifecycle_and_user_deletion_record_audit_with_filters_and_paging(media_api):
    client, engine, _, admin_headers, _ = media_api
    with Session(engine) as db:
        admin_id = db.scalar(select(models.User.id).where(models.User.email == "media_admin@example.com"))
        assert admin_id is not None

    gesture_id = str(uuid4())
    url = f"/admin/catalog/{gesture_id}"
    req_id = str(uuid4())

    created = client.post(
        "/admin/catalog",
        headers={**admin_headers, "X-Request-ID": req_id},
        json={"gesture_id": gesture_id, "title": "Привет", "category": "База"},
    )
    assert created.status_code == 201
    v1 = created.json()

    replaced = client.put(
        f"{url}/video",
        headers=admin_headers,
        data={"expected_version": v1["revision"]["version"]},
        files={"file": ("sign.mp4", tiny_mp4_bytes(), "video/mp4")},
    )
    assert replaced.status_code == 200
    v2 = replaced.json()

    edited = client.put(
        url,
        headers=admin_headers,
        json={
            "expected_version": v2["revision"]["version"],
            "title": "Привет",
            "description": "Описание",
            "category": "База",
            "source": SENSITIVE_SOURCE,
            "consent_reference": SENSITIVE_CONSENT,
            "learning_section": "alphabet",
            "alphabet_letter": "П",
        },
    )
    assert edited.status_code == 200
    v3 = edited.json()

    changes = client.post(
        f"{url}/transitions",
        headers=admin_headers,
        json={"expected_version": v3["revision"]["version"], "action": "request_changes", "note": SENSITIVE_NOTE},
    )
    assert changes.status_code == 200
    v4 = changes.json()

    approved = client.post(
        f"{url}/transitions",
        headers=admin_headers,
        json={"expected_version": v4["revision"]["version"], "action": "approve", "note": SENSITIVE_NOTE},
    )
    assert approved.status_code == 200
    v5 = approved.json()

    published = client.post(
        f"{url}/transitions",
        headers=admin_headers,
        json={"expected_version": v5["revision"]["version"], "action": "publish"},
    )
    assert published.status_code == 200
    v6 = published.json()

    unpublished = client.post(
        f"{url}/transitions",
        headers=admin_headers,
        json={"expected_version": v6["revision"]["version"], "action": "unpublish"},
    )
    assert unpublished.status_code == 200
    v7 = unpublished.json()

    archived = client.post(
        f"{url}/transitions",
        headers=admin_headers,
        json={"expected_version": v7["revision"]["version"], "action": "archive"},
    )
    assert archived.status_code == 200
    v8 = archived.json()

    restored = client.post(
        f"{url}/transitions",
        headers=admin_headers,
        json={"expected_version": v8["revision"]["version"], "action": "restore"},
    )
    assert restored.status_code == 200
    v9 = restored.json()

    withdrawn = client.post(
        f"{url}/transitions",
        headers=admin_headers,
        json={
            "expected_version": v9["revision"]["version"],
            "action": "withdraw_consent",
            "media_version": 2,
            "note": SENSITIVE_NOTE,
        },
    )
    assert withdrawn.status_code == 200

    victim = _seed_user(engine, username="victim_user")
    deleted = client.delete(f"/admin/users/{victim.id}", headers=admin_headers)
    assert deleted.status_code == 204

    all_events = client.get("/admin/audit", headers=admin_headers).json()
    assert all_events["total"] == 11
    actions = [item["action"] for item in all_events["items"]]
    assert actions == [
        "admin.user_deleted",
        "catalog.consent_withdrawn",
        "catalog.restored",
        "catalog.archived",
        "catalog.unpublished",
        "catalog.published",
        "catalog.approved",
        "catalog.changes_requested",
        "catalog.edited",
        "catalog.video_replaced",
        "catalog.created",
    ]
    created_item = all_events["items"][-1]
    assert created_item["entity_type"] == "catalog_gesture"
    assert created_item["entity_id"] == gesture_id
    assert created_item["entity_version"] == 1
    assert created_item["actor_id"] == admin_id
    assert created_item["request_id"] == req_id
    assert created_item["created_at"].endswith(("Z", "+00:00"))
    assert all_events["items"][1]["details"]["media_version"] == 2

    page1 = client.get("/admin/audit", headers=admin_headers, params={"offset": 0, "limit": 3}).json()
    page2 = client.get("/admin/audit", headers=admin_headers, params={"offset": 3, "limit": 3}).json()
    assert page1["total"] == 11 and len(page1["items"]) == 3
    assert len(page2["items"]) == 3
    assert {i["id"] for i in page1["items"]}.isdisjoint({i["id"] for i in page2["items"]})

    filtered_action = client.get(
        "/admin/audit", headers=admin_headers, params={"action": "catalog.published"}
    ).json()
    assert filtered_action["total"] == 1
    assert filtered_action["items"][0]["entity_version"] == 6

    filtered_entity = client.get(
        "/admin/audit",
        headers=admin_headers,
        params={"entity_type": "account", "entity_id": str(victim.id), "actor_id": admin_id},
    ).json()
    assert filtered_entity["total"] == 1
    assert filtered_entity["items"][0]["action"] == "admin.user_deleted"

    now = datetime.now(timezone.utc)
    bad_range = client.get(
        "/admin/audit",
        headers=admin_headers,
        params={"from_at": (now + timedelta(hours=1)).isoformat(), "to_at": now.isoformat()},
    )
    assert bad_range.status_code == 422
    bad_export_range = client.get(
        "/admin/audit/export",
        headers=admin_headers,
        params={"from_at": (now + timedelta(hours=1)).isoformat(), "to_at": now.isoformat()},
    )
    assert bad_export_range.status_code == 422

    in_range = client.get(
        "/admin/audit",
        headers=admin_headers,
        params={
            "from_at": (now - timedelta(minutes=5)).isoformat(),
            "to_at": (now + timedelta(minutes=5)).isoformat(),
        },
    ).json()
    assert in_range["total"] == 11


def test_diagnostics_export_anonymizes_identities_and_redacts_disallowed_details(media_api):
    client, engine, store, admin_headers, _ = media_api
    with Session(engine) as db:
        admin_user = db.scalar(select(models.User).where(models.User.email == "media_admin@example.com"))
        assert admin_user is not None
        admin_id = admin_user.id

    victim = _seed_user(engine, username="canary_victim")
    assert client.delete(f"/admin/users/{victim.id}", headers=admin_headers).status_code == 204

    gesture_id = str(uuid4())
    assert client.post(
        "/admin/catalog",
        headers=admin_headers,
        json={
            "gesture_id": gesture_id,
            "title": "Жест с канарейкой",
            "source": SENSITIVE_SOURCE,
            "consent_reference": SENSITIVE_CONSENT,
        },
    ).status_code == 201
    assert client.put(
        f"/admin/catalog/{gesture_id}/video",
        headers=admin_headers,
        data={"expected_version": 1},
        files={"file": ("canary.mp4", tiny_mp4_bytes(), "video/mp4")},
    ).status_code == 200
    (object_key,) = store.objects

    # Inject disallowed keys/values directly in DB to verify defense-in-depth redaction on export.
    with Session(engine) as db:
        db.add(models.AdminAuditEvent(
            action="catalog.edited",
            entity_type="catalog_gesture",
            entity_id=gesture_id,
            entity_version=3,
            actor_id=admin_id,
            details={
                "email": "leak@example.com",
                "token": "secret-jwt-canary",
                "signed_url": "https://s3.local/secret?X-Amz-Signature=abc",
                "password": "PassCanary123",
                "review_status": "draft",
                "learning_section": "https://evil.example/reset?token=leak",
                "via": "Bearer super-secret-canary",
                "alphabet_letter": "email=owner@example.com",
                "role": ["unexpected-list"],
            },
        ))
        db.commit()

    exported = client.get("/admin/audit/export", headers=admin_headers)
    assert exported.status_code == 200
    raw_text = exported.text
    for canary in (
        "media_admin@example.com",
        "media_admin",
        "canary_victim@example.com",
        "canary_victim",
        SENSITIVE_SOURCE,
        SENSITIVE_CONSENT,
        object_key,
        "leak@example.com",
        "secret-jwt-canary",
        "X-Amz-Signature",
        "PassCanary123",
        "super-secret-canary",
        "owner@example.com",
        "https://evil.example",
        "unexpected-list",
    ):
        assert canary not in raw_text

    payload = exported.json()
    assert payload["total"] == 4
    items = payload["items"]
    injected_item = next(item for item in items if item["action"] == "catalog.edited")
    assert injected_item["details"] == {"review_status": "draft"}
    assert re.fullmatch(r"actor_[0-9a-f]{24}", injected_item["actor_ref"])
    assert injected_item["entity_ref"] == gesture_id

    account_item = next(item for item in items if item["entity_type"] == "account")
    assert account_item["entity_type"] == "account"
    assert re.fullmatch(r"acct_[0-9a-f]{24}", account_item["entity_ref"])
    assert account_item["actor_ref"] == injected_item["actor_ref"]
    assert account_item["entity_ref"] != account_item["actor_ref"].replace("actor_", "acct_")
    assert "actor_id" not in account_item
    assert "entity_id" not in account_item

    # Pseudonyms stay deterministic across repeated exports.
    repeat = client.get("/admin/audit/export", headers=admin_headers).json()
    repeat_account = next(item for item in repeat["items"] if item["entity_type"] == "account")
    assert repeat_account["actor_ref"] == account_item["actor_ref"]
    assert repeat_account["entity_ref"] == account_item["entity_ref"]


def test_retention_purge_deletes_only_expired_audit_and_preserves_catalog_revisions(media_api, monkeypatch):
    client, engine, _, admin_headers, _ = media_api
    gesture_id = str(uuid4())
    assert client.post(
        "/admin/catalog", headers=admin_headers, json={"gesture_id": gesture_id, "title": "Старый жест"}
    ).status_code == 201

    now = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
    expired_at = now - timedelta(days=31)
    fresh_at = now - timedelta(days=5)

    with Session(engine) as db:
        # Backdate catalog revision beyond 30 days: purge must NEVER delete catalog history.
        revision = db.get(models.CatalogRevision, (gesture_id, 1))
        assert revision is not None
        revision.created_at = expired_at

        existing = db.scalar(select(models.AdminAuditEvent).where(models.AdminAuditEvent.entity_id == gesture_id))
        assert existing is not None
        existing.created_at = expired_at
        db.add(models.AdminAuditEvent(
            action="admin.role_bootstrapped",
            entity_type="account",
            entity_id="99",
            created_at=fresh_at,
            details={"role": "admin"},
        ))
        db.commit()

    from app.modules.audit import public as audit_log

    async def _run_purge(dry_run: bool):
        # Use a standalone async session bound to the same SQLite DB via app's override.
        from app.database import get_async_db
        from app.main import app

        gen = app.dependency_overrides[get_async_db]()
        session = await gen.__anext__()
        try:
            return await audit_log.purge_expired_events(session, retention_days=30, dry_run=dry_run, now=now)
        finally:
            await gen.aclose()

    import asyncio

    dry_result = asyncio.run(_run_purge(dry_run=True))
    assert dry_result.dry_run is True
    assert dry_result.matched_count == 1
    assert dry_result.deleted_count == 0

    apply_result = asyncio.run(_run_purge(dry_run=False))
    assert apply_result.dry_run is False
    assert apply_result.deleted_count == 1

    with Session(engine) as db:
        remaining_events = db.scalars(select(models.AdminAuditEvent)).all()
        assert len(remaining_events) == 1
        assert remaining_events[0].action == "admin.role_bootstrapped"
        assert db.get(models.CatalogRevision, (gesture_id, 1)) is not None


@pytest.mark.parametrize("flag,dry_run", [(None, True), ("--dry-run", True), ("--apply", False)])
def test_purge_cli_requires_explicit_apply(monkeypatch, capsys, flag, dry_run):
    captured = {}

    async def fake_execute(*, retention_days, dry_run):
        captured["retention_days"] = retention_days
        captured["dry_run"] = dry_run
        return AuditPurgeResult(retention_days or 30, "2026-11-13T12:00:00+00:00", 2, 0 if dry_run else 2, dry_run)

    monkeypatch.setattr(purge_cli, "execute", fake_execute)
    argv = ["--retention-days", "45", *([flag] if flag else [])]
    assert purge_cli.main(argv) == 0
    assert captured == {"retention_days": 45, "dry_run": dry_run}
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["dry_run"] is dry_run


@pytest.mark.parametrize("error,code", [(InvalidAuditFilterError, 2), (RuntimeError, 1)])
def test_purge_cli_reports_safe_errors(monkeypatch, capsys, error, code):
    async def fake_execute(*, retention_days, dry_run):
        raise error("postgresql://user:secret-password-canary@db/prod")

    monkeypatch.setattr(purge_cli, "execute", fake_execute)
    assert purge_cli.main(["--apply"]) == code
    output = capsys.readouterr()
    assert "secret-password-canary" not in output.out + output.err
    assert json.loads(output.out)["ok"] is False


@pytest.mark.parametrize("arguments", [["--retention-days", "0"], ["--retention-days", "366"],
                                       ["--retention-days", "secret-canary"], ["--apply", "--dry-run"]])
def test_purge_cli_rejects_invalid_arguments_without_echoing_input(capsys, arguments):
    with pytest.raises(SystemExit) as exc:
        purge_cli.main(arguments)
    assert exc.value.code == 2
    assert "secret-canary" not in capsys.readouterr().err
