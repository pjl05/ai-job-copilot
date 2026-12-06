"""Health check endpoint - pings DB and Redis."""
import time

from datetime import UTC, datetime
from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from app.core.config import settings
from app.db.redis import get_redis
from app.db.session import AsyncSessionLocal
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    db_ok = True
    redis_ok = True
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    try:
        r = get_redis()
        await r.ping()
    except Exception:
        redis_ok = False

    if db_ok and redis_ok:
        status = "ok"
    elif db_ok or redis_ok:
        status = "degraded"
    else:
        status = "down"

    return HealthResponse(
        status=status,
        version="0.2.0",
        env=settings.env,
        timestamp=datetime.now(UTC),
    )


@router.post("/dev/quota/reset")
async def reset_quota_for_user(user_id: str) -> dict:
    """DEBUG-ONLY: clears today's Redis quota counter for the given user.

    Returns 404 in production. Lets a developer unblock themselves after
    burning through the FREE_DAILY limit during testing.
    """
    if not settings.debug or settings.is_production:
        raise HTTPException(status_code=404, detail="not found")
    r = get_redis()
    key = f"quota:{user_id}:{time.strftime('%Y%m%d')}"
    deleted = await r.delete(key)
    return {"user_id": user_id, "key": key, "deleted": bool(deleted)}
