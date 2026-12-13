"""Public interface of the administrative audit and diagnostics module."""

from .dto import (
    AnonymizedAuditEventRecord,
    AuditAction,
    AuditEntityType,
    AuditEventPage,
    AuditEventRecord,
    AuditFilter,
    AuditPurgeResult,
    DiagnosticsExportPage,
)
from .errors import AuditError, InvalidAuditFilterError
from .service import (
    clear_actor,
    export_diagnostics,
    list_events,
    purge_expired_events,
    record_event,
)

__all__ = [
    "AnonymizedAuditEventRecord",
    "AuditAction",
    "AuditEntityType",
    "AuditError",
    "AuditEventPage",
    "AuditEventRecord",
    "AuditFilter",
    "AuditPurgeResult",
    "DiagnosticsExportPage",
    "InvalidAuditFilterError",
    "clear_actor",
    "export_diagnostics",
    "list_events",
    "purge_expired_events",
    "record_event",
]
