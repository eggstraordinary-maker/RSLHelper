"""Purge expired diagnostic audit events while preserving catalog revision history. Default: dry-run."""

import argparse
import asyncio
from dataclasses import asdict
import json

from app.modules.audit.errors import InvalidAuditFilterError


class SafeParser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "Invalid arguments; use --help.\n")


def retention_days_arg(value: str) -> int:
    days = int(value)
    if not (1 <= days <= 365):
        raise ValueError("Expected retention days between 1 and 365")
    return days


async def execute(*, retention_days: int | None, dry_run: bool):
    # Lazy imports keep configuration validation/DSN failures inside safe handling.
    from app.database import AsyncSessionLocal, async_engine
    from app.modules.audit import public as audit_log

    try:
        async with AsyncSessionLocal() as session:
            return await audit_log.purge_expired_events(
                session, retention_days=retention_days, dry_run=dry_run
            )
    finally:
        await async_engine.dispose()


def main(argv=None) -> int:
    parser = SafeParser(description=__doc__)
    parser.add_argument(
        "--retention-days",
        type=retention_days_arg,
        default=None,
        help="Retention period in days (1..365; defaults to configured AUDIT_RETENTION_DAYS)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Delete expired diagnostic audit events")
    mode.add_argument("--dry-run", action="store_true", help="Count expired events without deleting (default)")
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(execute(retention_days=args.retention_days, dry_run=not args.apply))
        print(json.dumps({"ok": True, **asdict(result)}))
        return 0
    except InvalidAuditFilterError:
        result, code = {"ok": False, "error": "invalid_retention_days"}, 2
    except Exception as error:
        result, code = {"ok": False, "error": "purge_unavailable", "error_type": type(error).__name__}, 1
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
