"""Transactional audit, anonymization and retention checks on migrated PostgreSQL."""

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app import models
from app.modules.accounts import public as accounts
from app.modules.accounts import repository as account_repo
from app.modules.audit import public as audit_log
from app.modules.catalog import editor as catalog_editor
from app.modules.catalog.dto import DraftFields
from app.modules.catalog.errors import MediaUnavailableError
import test_accounts_postgresql

pytestmark = pytest.mark.asyncio
pg_api = test_accounts_postgresql.pg_api
seed_user = test_accounts_postgresql.seed_user
headers = test_accounts_postgresql.headers


async def test_audit_records_events_and_preserves_history_when_actor_deleted(pg_api):
    client, engine, _ = pg_api
    admin_a = seed_user(engine, "pg_audit_admin_a", role="admin")
    admin_b = seed_user(engine, "pg_audit_admin_b", role="admin")
    victim = seed_user(engine, "pg_audit_victim", role="user")

    gesture_id = str(uuid4())
    created = await client.post(
        "/admin/catalog",
        headers=headers(admin_a),
        json={
            "gesture_id": gesture_id,
            "title": "PostgreSQL жест",
            "source": "PG private source",
            "consent_reference": "PG private consent",
        },
    )
    assert created.status_code == 201

    edited = await client.put(
        f"/admin/catalog/{gesture_id}",
        headers=headers(admin_a),
        json={"expected_version": 1, "title": "PostgreSQL жест 2", "category": "База"},
    )
    assert edited.status_code == 200

    # Delete victim using admin_b, then delete admin_a using admin_b -> admin_a audit rows keep actor_id=NULL.
    assert (await client.delete(f"/admin/users/{victim['id']}", headers=headers(admin_b))).status_code == 204
    assert (await client.delete(f"/admin/users/{admin_a['id']}", headers=headers(admin_b))).status_code == 204

    listing = await client.get("/admin/audit", headers=headers(admin_b))
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 4
    assert [item["action"] for item in body["items"]] == [
        "admin.user_deleted",
        "admin.user_deleted",
        "catalog.edited",
        "catalog.created",
    ]
    assert body["items"][2]["actor_id"] is None
    assert body["items"][3]["actor_id"] is None
    assert body["items"][0]["actor_id"] == admin_b["id"]

    exported = await client.get("/admin/audit/export", headers=headers(admin_b))
    assert exported.status_code == 200
    export_text = exported.text
    for secret in (
        admin_a["email"],
        admin_b["email"],
        victim["email"],
        "PG private source",
        "PG private consent",
    ):
        assert secret not in export_text
    export_body = exported.json()
    assert export_body["items"][0]["entity_ref"].startswith("acct_")
    assert export_body["items"][0]["actor_ref"].startswith("actor_")
    assert export_body["items"][2]["actor_ref"] is None


async def test_failed_transactions_never_leave_audit_rows_on_postgresql(pg_api, monkeypatch):
    client, engine, _ = pg_api
    admin = seed_user(engine, "pg_rollback_admin", role="admin")
    victim = seed_user(engine, "pg_rollback_victim", role="user")
    candidate = seed_user(engine, "pg_rollback_candidate", role="user")

    engine_async = create_async_engine(engine.url.set(drivername="postgresql+asyncpg"), poolclass=NullPool)
    sessions = async_sessionmaker(engine_async, expire_on_commit=False)
    try:
        # 1. Version conflict on catalog edit creates no audit row.
        gesture_id = str(uuid4())
        assert (
            await client.post(
                "/admin/catalog", headers=headers(admin), json={"gesture_id": gesture_id, "title": "Rollback"}
            )
        ).status_code == 201
        conflict = await client.put(
            f"/admin/catalog/{gesture_id}",
            headers=headers(admin),
            json={"expected_version": 99, "title": "Should fail"},
        )
        assert conflict.status_code == 409

        # 2. Failure after catalog append_revision rolls back revision AND audit row.
        async def fail_audit_after_revision(*args, **kwargs):
            raise RuntimeError("Simulated audit persistence failure")

        monkeypatch.setattr(audit_log, "record_event", fail_audit_after_revision)
        async with sessions() as db:
            with pytest.raises(MediaUnavailableError):
                await catalog_editor.edit_gesture(
                    db, gesture_id, 1, DraftFields(title="Broken"), admin["id"]
                )
        monkeypatch.undo()

        # 3. Failure during delete_account after delete_user rolls back user AND audit row.
        original_delete_user = account_repo.delete_user

        async def fail_delete_after_remove(db, user):
            await original_delete_user(db, user)
            raise RuntimeError("Simulated account deletion failure")

        monkeypatch.setattr(account_repo, "delete_user", fail_delete_after_remove)
        async with sessions() as db:
            with pytest.raises(RuntimeError, match="Simulated account deletion failure"):
                await accounts.delete_account(db, victim["id"], admin_id=admin["id"])
        monkeypatch.undo()

        # 4. Dry-run bootstrap_admin and failed bootstrap_admin create no audit row.
        async with sessions() as db:
            preview = await accounts.bootstrap_admin(db, candidate["id"], dry_run=True)
            assert preview.dry_run and preview.change_required

        original_set_role = account_repo.set_role

        async def fail_bootstrap_after_role(db, user, role):
            await original_set_role(db, user, role)
            raise RuntimeError("Simulated bootstrap failure")

        monkeypatch.setattr(account_repo, "set_role", fail_bootstrap_after_role)
        async with sessions() as db:
            with pytest.raises(RuntimeError, match="Simulated bootstrap failure"):
                await accounts.bootstrap_admin(db, candidate["id"], dry_run=False)
        monkeypatch.undo()

        # Successful apply creates exactly one bootstrap audit row.
        async with sessions() as db:
            applied = await accounts.bootstrap_admin(db, candidate["id"], dry_run=False)
            assert not applied.dry_run and applied.change_required
    finally:
        await engine_async.dispose()

    with Session(engine) as db:
        assert db.get(models.CatalogGesture, gesture_id).version == 1
        assert db.get(models.User, victim["id"]) is not None
        assert db.get(models.User, candidate["id"]).role == "admin"
        events = db.scalars(select(models.AdminAuditEvent).order_by(models.AdminAuditEvent.id)).all()
        assert [(event.action, event.entity_id) for event in events] == [
            ("catalog.created", gesture_id),
            ("admin.role_bootstrapped", str(candidate["id"])),
        ]


async def test_purge_cli_deletes_expired_diagnostics_without_touching_catalog_revisions(pg_api):
    client, engine, _ = pg_api
    admin = seed_user(engine, "pg_purge_admin", role="admin")
    gesture_id = str(uuid4())
    assert (
        await client.post(
            "/admin/catalog", headers=headers(admin), json={"gesture_id": gesture_id, "title": "Keep revision"}
        )
    ).status_code == 201

    old_timestamp = datetime.now(timezone.utc) - timedelta(days=35)
    with Session(engine) as db:
        revision = db.get(models.CatalogRevision, (gesture_id, 1))
        assert revision is not None
        revision.created_at = old_timestamp
        audit_row = db.scalar(select(models.AdminAuditEvent).where(models.AdminAuditEvent.entity_id == gesture_id))
        assert audit_row is not None
        audit_row.created_at = old_timestamp
        db.add(models.AdminAuditEvent(
            action="admin.role_bootstrapped",
            entity_type="account",
            entity_id=str(admin["id"]),
            created_at=datetime.now(timezone.utc) - timedelta(days=1),
            details={"role": "admin"},
        ))
        db.commit()

    env = {
        **os.environ,
        "DATABASE_URL": engine.url.render_as_string(hide_password=False),
        "DATABASE_URL_ASYNC": engine.url.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False),
    }
    dry = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "scripts.purge_audit_events", "--dry-run"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert dry.returncode == 0
    assert json.loads(dry.stdout)["matched_count"] == 1
    assert json.loads(dry.stdout)["deleted_count"] == 0

    applied = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "scripts.purge_audit_events", "--apply"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert applied.returncode == 0
    assert json.loads(applied.stdout)["deleted_count"] == 1

    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(models.AdminAuditEvent)) == 1
        assert db.scalar(select(models.AdminAuditEvent.action)) == "admin.role_bootstrapped"
        assert db.get(models.CatalogRevision, (gesture_id, 1)) is not None
