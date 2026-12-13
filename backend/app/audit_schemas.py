"""HTTP contracts for the administrative audit trail and anonymized diagnostics export."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.audit.dto import AuditAction, AuditEntityType, AuditScalar


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description="Monotonic audit event ID")
    created_at: datetime = Field(description="UTC timestamp of the committed event")
    action: AuditAction = Field(description="Static administrative or catalog action name")
    entity_type: AuditEntityType = Field(description="Target entity domain")
    entity_id: str | None = Field(description="Target entity identifier (gesture UUID or account ID)")
    entity_version: int | None = Field(description="Target entity revision number, when applicable")
    actor_id: int | None = Field(description="Internal administrator user ID, or null if cleared/operator CLI")
    request_id: str | None = Field(description="Correlated X-Request-ID value, when available")
    details: dict[str, AuditScalar] = Field(description="Non-personal technical attributes without credentials")


class AuditEventListResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total: int = Field(ge=0, description="Total matching audit events")
    offset: int = Field(ge=0, description="Pagination offset in records")
    limit: int = Field(ge=1, description="Maximum items returned on this page")
    items: list[AuditEventResponse]


class AnonymizedAuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(description="Monotonic audit event ID")
    created_at: datetime = Field(description="UTC timestamp of the committed event")
    action: AuditAction = Field(description="Static administrative or catalog action name")
    entity_type: AuditEntityType = Field(description="Target entity domain")
    entity_ref: str | None = Field(
        description="Pseudonymous HMAC reference for accounts or non-personal gesture UUID for catalog events",
    )
    entity_version: int | None = Field(description="Target entity revision number, when applicable")
    actor_ref: str | None = Field(description="Pseudonymous HMAC actor reference without user IDs or PII")
    request_id: str | None = Field(description="Correlated X-Request-ID value, when available")
    details: dict[str, AuditScalar] = Field(description="Sanitized non-personal technical attributes")


class DiagnosticsExportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    schema_version: Literal["1.0"] = Field(description="Diagnostics export format version")
    exported_at: datetime = Field(description="UTC timestamp when the export was generated")
    retention_days: int = Field(ge=1, le=365, description="Configured diagnostics retention period in days")
    total: int = Field(ge=0, description="Total matching events")
    offset: int = Field(ge=0, description="Pagination offset in records")
    limit: int = Field(ge=1, description="Maximum items included in this export page")
    items: list[AnonymizedAuditEventResponse]
