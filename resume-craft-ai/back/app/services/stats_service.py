"""Stats service: real-time Redis counters + lazy daily aggregation.

Counters live in Redis with a 7-day TTL (hot path, atomic INCR/SADD).
Historical daily values are persisted to the `daily_stats` table on
first admin read via backfill_daily_stats — no scheduler needed, which
keeps the BaoTa deployment ops-free. Days older than the Redis TTL that
were never backfilled are unrecoverable (logged as 0).

Redis key layout (all with 7d TTL):
  stats:page_views:{YYYYMMDD}        -> INCR counter
  stats:demo_logins:{YYYYMMDD}       -> INCR counter
  stats:demo_unique_users:{YYYYMMDD} -> SET of user_ids (SCARD for count)

All Redis ops are best-effort: if Redis is down, counters silently skip
and reads return 0. The request flow must not depend on stats availability.
"""
from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.redis import get_redis
from app.models import DailyStat

_log = get_logger(__name__)

# metric_name constants (stored in daily_stats.metric_name)
PAGE_VIEWS = "page_views"
DEMO_LOGINS = "demo_logins"
DEMO_UNIQUE_USERS = "demo_unique_users"

_ALL_METRICS = (PAGE_VIEWS, DEMO_LOGINS, DEMO_UNIQUE_USERS)
_REDIS_TTL_SECONDS = 7 * 24 * 3600


def _date_key(metric: str, d: date) -> str:
    return f"stats:{metric}:{d.strftime('%Y%m%d')}"


def _new_id() -> str:
    return uuid.uuid4().hex


# ------------------------------------------------------------------
# Write paths (hot)
# ------------------------------------------------------------------

async def incr_daily_access() -> None:
    """Increment today's project-open counter (called by /stats/heartbeat)."""
    try:
        r = get_redis()
        key = _date_key(PAGE_VIEWS, date.today())
        await r.incr(key)
        await r.expire(key, _REDIS_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001
        _log.warning("stats_incr_daily_access_failed", error=str(e))


async def incr_demo_login(user_id: str) -> None:
    """Count a demo-account login: total logins + unique user set."""
    try:
        r = get_redis()
        today = date.today()
        logins_key = _date_key(DEMO_LOGINS, today)
        users_key = _date_key(DEMO_UNIQUE_USERS, today)
        await r.incr(logins_key)
        await r.sadd(users_key, user_id)
        await r.expire(logins_key, _REDIS_TTL_SECONDS)
        await r.expire(users_key, _REDIS_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001
        _log.warning("stats_incr_demo_login_failed", error=str(e))


# ------------------------------------------------------------------
# Read paths (cold / admin)
# ------------------------------------------------------------------

async def _redis_get_int(metric: str, d: date) -> int:
    """Read a counter for a date. For SET-backed metrics (demo_unique_users)
    this returns SCARD; for INCR-backed metrics it returns GET."""
    try:
        r = get_redis()
        key = _date_key(metric, d)
        if metric == DEMO_UNIQUE_USERS:
            return int(await r.scard(key))
        val = await r.get(key)
        return int(val) if val is not None else 0
    except Exception as e:  # noqa: BLE001
        _log.warning("stats_redis_read_failed", metric=metric, error=str(e))
        return 0


async def get_today_stats() -> dict[str, int]:
    """Real-time today snapshot from Redis (no DB hit)."""
    today = date.today()
    return {
        PAGE_VIEWS: await _redis_get_int(PAGE_VIEWS, today),
        DEMO_LOGINS: await _redis_get_int(DEMO_LOGINS, today),
        DEMO_UNIQUE_USERS: await _redis_get_int(DEMO_UNIQUE_USERS, today),
    }


async def backfill_daily_stats(db: AsyncSession) -> None:
    """Persist any missing historical days from Redis into daily_stats.

    Only backfills the 6 days before today (today is still live in Redis
    and read in real time). For each (date, metric) missing from the
    table, read the Redis value and upsert. If Redis has no value (key
    expired), skip — that day's data is unrecoverable and we don't want
    to write a misleading 0.
    """
    today = date.today()
    for offset in range(1, 7):  # yesterday .. 6 days ago
        d = today - timedelta(days=offset)
        existing = {
            row.metric_name
            for row in await db.scalars(
                select(DailyStat).where(DailyStat.stat_date == d)
            )
        }
        rows_to_upsert = []
        for metric in _ALL_METRICS:
            if metric in existing:
                continue
            val = await _redis_get_int(metric, d)
            if val <= 0:
                # Redis expired or zero — don't fabricate a 0 row.
                continue
            rows_to_upsert.append(
                {
                    "id": _new_id(),
                    "stat_date": d,
                    "metric_name": metric,
                    "metric_value": val,
                }
            )
        if not rows_to_upsert:
            continue
        stmt = mysql_insert(DailyStat).values(rows_to_upsert)
        stmt = stmt.on_duplicate_key_update(metric_value=stmt.inserted.metric_value)
        await db.execute(stmt)
    try:
        await db.commit()
    except Exception as e:  # noqa: BLE001
        _log.warning("stats_backfill_commit_failed", error=str(e))
        await db.rollback()


async def get_daily_stats(db: AsyncSession, days: int = 30) -> list[dict[str, Any]]:
    """Return last `days` days of stats, oldest first.

    Triggers backfill first so recent days are persisted, then reads the
    table. Today's row is overlaid with the live Redis value so the chart
    reflects the current day in progress.
    """
    await backfill_daily_stats(db)

    today = date.today()
    start = today - timedelta(days=days - 1)

    rows = await db.scalars(
        select(DailyStat).where(DailyStat.stat_date >= start, DailyStat.stat_date <= today)
    )

    # Build {date: {metric: value}} skeleton with zeros.
    by_date: dict[date, dict[str, Any]] = {
        start + timedelta(days=i): {
            "date": (start + timedelta(days=i)).isoformat(),
            PAGE_VIEWS: 0,
            DEMO_LOGINS: 0,
            DEMO_UNIQUE_USERS: 0,
        }
        for i in range(days)
    }

    for row in rows:
        if row.stat_date in by_date:
            by_date[row.stat_date][row.metric_name] = row.metric_value

    # Overlay today's live Redis values (table may not have today yet).
    today_live = await get_today_stats()
    by_date[today][PAGE_VIEWS] = today_live[PAGE_VIEWS]
    by_date[today][DEMO_LOGINS] = today_live[DEMO_LOGINS]
    by_date[today][DEMO_UNIQUE_USERS] = today_live[DEMO_UNIQUE_USERS]

    return list(by_date.values())
