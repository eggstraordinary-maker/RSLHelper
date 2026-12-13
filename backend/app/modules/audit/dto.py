"""Typed DTOs for administrative audit events, diagnostics export and retention."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

AuditAction = Literal[
    "catalog.created",
    "catalog.edited",
    "catalog.video_replaced",
    "catalog.approved",
    "catalog.changes_requested",
    "catalog.published",
    "catalog.unpublished",
    "catalog.archived",
    "catalog.restored",
    "catalog.consent_withdrawn",
    "admin.user_deleted",
    "admin.role_bootstrapped",
]

AuditEntityType = Literal["account", "catalog_gesture"]
AuditScalar = str | int | bool | None

ALLOWED_DETAIL_KEYS = frozenset({
    "review_status",
    "learning_section",
    "alphabet_letter",
    "published_version",
    "archived",
    "media_version",
    "role",
    "via",
})


@dataclass(frozen=True)
class AuditFilter:
    action: AuditAction | None = None
    entity_type: AuditEntityType | None = None
    entity_id: str | None = None
    actor_id: int | None = None
    from_at: datetime | None = None
    to_at: datetime | None = None
    offset: int = 0
    limit: int = 50


@dataclass(frozen=True)
class AuditEventRecord:
    id: int
    created_at: datetime
    action: AuditAction
    entity_type: AuditEntityType
    entity_id: str | None
    entity_version: int | None
    actor_id: int | None
    request_id: str | None
    details: dict[str, AuditScalar]


@dataclass(frozen=True)
class AuditEventPage:
    total: int
    offset: int
    limit: int
    items: tuple[AuditEventRecord, ...]


@dataclass(frozen=True)
class AnonymizedAuditEventRecord:
    id: int
    created_at: datetime
    action: AuditAction
    entity_type: AuditEntityType
    entity_ref: str | None
    entity_version: int | None
    actor_ref: str | None
    request_id: str | None
    details: dict[str, AuditScalar]


@dataclass(frozen=True)
class DiagnosticsExportPage:
    schema_version: Literal["1.0"]
    exported_at: datetime
    retention_days: int
    total: int
    offset: int
    limit: int
    items: tuple[AnonymizedAuditEventRecord, ...]


@dataclass(frozen=True)
class AuditPurgeResult:
    retention_days: int
    cutoff: str
    matched_count: int
    deleted_count: int
    dry_run: bool
