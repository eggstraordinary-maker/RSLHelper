"""Database persistence and queries for admin_audit_events without commit ownership."""

from datetime import datetime, timezone

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AdminAuditEvent

from .dto import AuditFilter


async def clock(db: AsyncSession) -> datetime:
    if db.get_bind().dialect.name == "postgresql":
        return await db.scalar(select(func.clock_timestamp()))
    return datetime.now(timezone.utc)


async def add_event(
    db: AsyncSession,
    *,
    created_at: datetime,
    action: str,
    entity_type: str,
    entity_id: str | None,
    entity_version: int | None,
    actor_id: int | None,
    request_id: str | None,
    details: dict[str, str | int | bool | None],
) -> AdminAuditEvent:
    event = AdminAuditEvent(
        created_at=created_at,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        entity_version=entity_version,
        actor_id=actor_id,
        request_id=request_id,
        details=details,
    )
    db.add(event)
    await db.flush()
    return event


async def clear_actor(db: AsyncSession, actor_id: int) -> None:
    await db.execute(
        update(AdminAuditEvent)
        .where(AdminAuditEvent.actor_id == actor_id)
        .values(actor_id=None)
    )
    await db.flush()


def _conditions(filters: AuditFilter) -> list:
    conditions = []
    if filters.action is not None:
        conditions.append(AdminAuditEvent.action == filters.action)
    if filters.entity_type is not None:
        conditions.append(AdminAuditEvent.entity_type == filters.entity_type)
    if filters.entity_id is not None:
        conditions.append(AdminAuditEvent.entity_id == filters.entity_id)
    if filters.actor_id is not None:
        conditions.append(AdminAuditEvent.actor_id == filters.actor_id)
    if filters.from_at is not None:
        conditions.append(AdminAuditEvent.created_at >= filters.from_at)
    if filters.to_at is not None:
        conditions.append(AdminAuditEvent.created_at <= filters.to_at)
    return conditions


async def query_events(
    db: AsyncSession, filters: AuditFilter
) -> tuple[int, list[AdminAuditEvent]]:
    conditions = _conditions(filters)
    total = int(
        await db.scalar(
            select(func.count()).select_from(AdminAuditEvent).where(*conditions)
        )
        or 0
    )
    rows = list(
        (
            await db.scalars(
                select(AdminAuditEvent)
                .where(*conditions)
                .order_by(AdminAuditEvent.created_at.desc(), AdminAuditEvent.id.desc())
                .offset(filters.offset)
                .limit(filters.limit)
            )
        ).all()
    )
    return total, rows


async def count_expired(db: AsyncSession, cutoff: datetime) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(AdminAuditEvent)
            .where(AdminAuditEvent.created_at < cutoff)
        )
        or 0
    )


async def delete_expired(db: AsyncSession, cutoff: datetime) -> int:
    result = await db.execute(
        delete(AdminAuditEvent).where(AdminAuditEvent.created_at < cutoff)
    )
    return int(result.rowcount or 0)
