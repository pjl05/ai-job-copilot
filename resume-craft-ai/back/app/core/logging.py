"""Structured logging via structlog."""
import logging
import sys

import structlog

from app.core.config import settings

_setup_done = False


def setup_logging() -> None:
    global _setup_done
    if _setup_done:
        return

    # 清除 root logger 已有 handler，防止 basicConfig 重复调用导致日志打两遍
    root_logger = logging.getLogger()
    for h in list(root_logger.handlers):
        root_logger.removeHandler(h)

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
    )

    # SQLAlchemy engine 日志：默认提升到 WARNING，避免启动/运行时刷屏 SQL 语句
    # 只有明确设置 SQL_ECHO=true 时才降到 INFO 输出 SQL
    sa_engine_logger = logging.getLogger("sqlalchemy.engine")
    sa_pool_logger = logging.getLogger("sqlalchemy.pool")
    if settings.sql_echo:
        sa_engine_logger.setLevel(logging.INFO)
        sa_pool_logger.setLevel(logging.INFO)
    else:
        sa_engine_logger.setLevel(logging.WARNING)
        sa_pool_logger.setLevel(logging.WARNING)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer() if settings.debug else structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, settings.log_level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )

    _setup_done = True


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
