"""Domain errors for administrative audit queries and retention."""


class AuditError(Exception):
    pass


class InvalidAuditFilterError(AuditError):
    pass
