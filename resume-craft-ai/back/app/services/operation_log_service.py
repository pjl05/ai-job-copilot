"""Operation log service: write audit entries.

log_operation is fire-and-forget by design — it must never break the
request that triggered it. All exceptions are swallowed and logged via
structlog so the caller's business logic stays unaffected.
"""
from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import OperationLog, OperationType

_log = get_logger(__name__)


def _new_id() -> str:
    return uuid.uuid4().hex  # 32 hex chars, no dashes


async def log_operation(
    db: AsyncSession,
    *,
    user_id: str | None,
    operation_type: OperationType | str,
    detail: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    path: str | None = None,
) -> None:
    """Append one audit row. Best-effort: failures are logged, not raised.

    Uses db.add without its own commit — the caller's request transaction
    will flush it. If the caller rolls back, the log row rolls back too,
    which is acceptable (a failed action's audit trail is less important
    than the action itself). For actions that we always want recorded
    even on downstream failure (e.g. LOGIN attempts), call this after the
    action succeeds and commit alongside, or use a fresh session.
    """
    try:
        op_value = operation_type.value if isinstance(operation_type, OperationType) else str(operation_type)
        entry = OperationLog(
            id=_new_id(),
            user_id=user_id,
            operation_type=op_value,
            detail=detail,
            ip_address=ip_address,
            user_agent=user_agent,
            path=path,
        )
        db.add(entry)
        # Flush so the row is visible in this transaction without forcing
        # an early commit. The caller controls commit timing.
        await db.flush()
    except Exception as e:  # noqa: BLE001
        _log.warning("operation_log_write_failed", error=str(e), op=operation_type)


async def log_operation_independent(
    db_factory,
    *,
    user_id: str | None,
    operation_type: OperationType | str,
    detail: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    path: str | None = None,
) -> None:
    """Write an audit row in its own short-lived session + commit.

    Use this when the audit entry must survive regardless of what the
    caller does next (e.g. login audit should persist even if the login
    response builder throws). `db_factory` is an async callable returning
    an AsyncSession context manager (typically `async_sessionmaker`).
    """
    try:
        op_value = operation_type.value if isinstance(operation_type, OperationType) else str(operation_type)
        async with db_factory() as session:
            entry = OperationLog(
                id=_new_id(),
                user_id=user_id,
                operation_type=op_value,
                detail=detail,
                ip_address=ip_address,
                user_agent=user_agent,
                path=path,
            )
            session.add(entry)
            await session.commit()
    except Exception as e:  # noqa: BLE001
        _log.warning("operation_log_write_failed", error=str(e), op=operation_type)
