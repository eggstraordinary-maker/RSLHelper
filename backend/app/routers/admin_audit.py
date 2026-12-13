"""Admin-only HTTP transport for querying the audit log and exporting anonymized diagnostics."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_schemas import AuditEventListResponse, DiagnosticsExportResponse
from app.database import get_async_db
from app.dependencies import get_current_admin_user
from app.modules.audit import public as audit_log
from app.schemas import UserResponse

Admin = Annotated[UserResponse, Depends(get_current_admin_user)]
Database = Annotated[AsyncSession, Depends(get_async_db)]

router = APIRouter(
    prefix="/admin/audit",
    tags=["admin audit"],
    responses={
        401: {"description": "Требуется вход"},
        403: {"description": "Требуется роль администратора"},
        422: {"description": "Недопустимые параметры фильтрации"},
    },
)


@router.get(
    "",
    response_model=AuditEventListResponse,
    summary="Получить события административного журнала",
    description="Возвращает зафиксированные события администрирования и каталога в порядке убывания времени.",
)
async def list_audit_events(
    response: Response,
    _admin: Admin,
    db: Database,
    action: audit_log.AuditAction | None = Query(default=None),
    entity_type: audit_log.AuditEntityType | None = Query(default=None),
    entity_id: str | None = Query(default=None, min_length=1, max_length=64),
    actor_id: int | None = Query(default=None, ge=1, le=2_147_483_647),
    from_at: datetime | None = Query(default=None),
    to_at: datetime | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=2_147_483_647),
    limit: int = Query(default=50, ge=1, le=100),
):
    response.headers["Cache-Control"] = "no-store"
    filters = audit_log.AuditFilter(
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=actor_id,
        from_at=from_at,
        to_at=to_at,
        offset=offset,
        limit=limit,
    )
    try:
        return await audit_log.list_events(db, filters)
    except audit_log.InvalidAuditFilterError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.get(
    "/export",
    response_model=DiagnosticsExportResponse,
    summary="Выгрузить обезличенную диагностику журнала",
    description="Возвращает события журнала с HMAC-псевдонимами вместо идентификаторов пользователей и без секретов.",
)
async def export_diagnostics(
    response: Response,
    _admin: Admin,
    db: Database,
    action: audit_log.AuditAction | None = Query(default=None),
    entity_type: audit_log.AuditEntityType | None = Query(default=None),
    from_at: datetime | None = Query(default=None),
    to_at: datetime | None = Query(default=None),
    offset: int = Query(default=0, ge=0, le=2_147_483_647),
    limit: int = Query(default=1000, ge=1, le=5000),
):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Disposition"] = 'attachment; filename="diagnostics-export.json"'
    filters = audit_log.AuditFilter(
        action=action,
        entity_type=entity_type,
        from_at=from_at,
        to_at=to_at,
        offset=offset,
        limit=limit,
    )
    try:
        return await audit_log.export_diagnostics(db, filters)
    except audit_log.InvalidAuditFilterError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
