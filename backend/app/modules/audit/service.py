"""Administrative audit event recording, anonymized export and retention purge."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import AdminAuditEvent
from app.privacy import audit as privacy_audit
from app.privacy import redact, request_id as request_id_var

from . import repository as repo
from .dto import (
    ALLOWED_DETAIL_KEYS,
    AnonymizedAuditEventRecord,
    AuditAction,
    AuditEntityType,
    AuditEventPage,
    AuditEventRecord,
    AuditFilter,
    AuditPurgeResult,
    AuditScalar,
    DiagnosticsExportPage,
)
from .errors import InvalidAuditFilterError


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _sanitize_details(raw: Mapping[str, Any] | None) -> dict[str, AuditScalar]:
    if not isinstance(raw, Mapping):
        return {}
    sanitized: dict[str, AuditScalar] = {}
    for key, value in raw.items():
        if key not in ALLOWED_DETAIL_KEYS:
            continue
        if value is None or isinstance(value, bool) or isinstance(value, int):
            sanitized[key] = value
        elif isinstance(value, str):
            lowered = value.casefold()
            if "@" in value or "://" in value or "bearer " in lowered:
                continue
            sanitized[key] = redact(value)[:64]
    return sanitized


def _pseudonym(kind: str, raw_value: str) -> str:
    payload = f"rslhelper:audit-export:v1:{kind}:{raw_value}".encode("utf-8")
    digest = hmac.new(settings.secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()[:24]
    return f"{kind}_{digest}"


async def record_event(
    db: AsyncSession,
    *,
    action: AuditAction,
    entity_type: AuditEntityType,
    entity_id: str | None = None,
    entity_version: int | None = None,
    actor_id: int | None = None,
    details: Mapping[str, Any] | None = None,
) -> AdminAuditEvent:
    """Append an audit row inside the caller's active database transaction."""
    correlation = request_id_var.get()
    request_id = None if not correlation or correlation == "-" else correlation[:64]
    return await repo.add_event(
        db,
        created_at=datetime.now(timezone.utc),
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        entity_version=entity_version,
        actor_id=actor_id,
        request_id=request_id,
        details=_sanitize_details(details),
    )


async def clear_actor(db: AsyncSession, actor_id: int) -> None:
    """Nullify actor references before deleting an account inside the same transaction."""
    await repo.clear_actor(db, actor_id)


def _normalize_filters(filters: AuditFilter) -> AuditFilter:
    from_at = _utc(filters.from_at) if filters.from_at is not None else None
    to_at = _utc(filters.to_at) if filters.to_at is not None else None
    if from_at is not None and to_at is not None and from_at > to_at:
        raise InvalidAuditFilterError("from_at must not be later than to_at")
    return replace(filters, from_at=from_at, to_at=to_at)


async def list_events(db: AsyncSession, filters: AuditFilter) -> AuditEventPage:
    normalized = _normalize_filters(filters)
    total, rows = await repo.query_events(db, normalized)
    items = tuple(
        AuditEventRecord(
            id=row.id,
            created_at=_utc(row.created_at),
            action=row.action,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            entity_version=row.entity_version,
            actor_id=row.actor_id,
            request_id=row.request_id,
            details=_sanitize_details(row.details),
        )
        for row in rows
    )
    return AuditEventPage(total=total, offset=normalized.offset, limit=normalized.limit, items=items)


async def export_diagnostics(db: AsyncSession, filters: AuditFilter) -> DiagnosticsExportPage:
    normalized = _normalize_filters(filters)
    total, rows = await repo.query_events(db, normalized)
    exported_at = _utc(await repo.clock(db))
    items = tuple(
        AnonymizedAuditEventRecord(
            id=row.id,
            created_at=_utc(row.created_at),
            action=row.action,
            entity_type=row.entity_type,
            entity_ref=(
                None
                if row.entity_id is None
                else (_pseudonym("acct", row.entity_id) if row.entity_type == "account" else row.entity_id)
            ),
            entity_version=row.entity_version,
            actor_ref=_pseudonym("actor", str(row.actor_id)) if row.actor_id is not None else None,
            request_id=row.request_id,
            details=_sanitize_details(row.details),
        )
        for row in rows
    )
    return DiagnosticsExportPage(
        schema_version="1.0",
        exported_at=exported_at,
        retention_days=settings.audit_retention_days,
        total=total,
        offset=normalized.offset,
        limit=normalized.limit,
        items=items,
    )


async def purge_expired_events(
    db: AsyncSession,
    *,
    retention_days: int | None = None,
    dry_run: bool = True,
    now: datetime | None = None,
) -> AuditPurgeResult:
    days = settings.audit_retention_days if retention_days is None else retention_days
    if not (1 <= days <= 365):
        raise InvalidAuditFilterError("retention_days must be between 1 and 365")
    try:
        effective_now = _utc(now) if now is not None else _utc(await repo.clock(db))
        cutoff = effective_now - timedelta(days=days)
        if dry_run:
            matched = await repo.count_expired(db, cutoff)
            await db.rollback()
            return AuditPurgeResult(
                retention_days=days,
                cutoff=cutoff.isoformat(),
                matched_count=matched,
                deleted_count=0,
                dry_run=True,
            )
        deleted = await repo.delete_expired(db, cutoff)
        await db.commit()
        privacy_audit("audit.purged")
        return AuditPurgeResult(
            retention_days=days,
            cutoff=cutoff.isoformat(),
            matched_count=deleted,
            deleted_count=deleted,
            dry_run=False,
        )
    except BaseException:
        await db.rollback()
        raise
