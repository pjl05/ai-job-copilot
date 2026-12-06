"""Stats endpoints: anonymous session heartbeat.

Called by the frontend once per browser session (App.vue onMounted,
guarded by sessionStorage) to count project opens. No auth — anonymous
visits must be counted too. The counter is a single Redis INCR, so the
cost is negligible and the endpoint is safe to expose unauthenticated.
"""
from fastapi import APIRouter

from app.services import stats_service

router = APIRouter(prefix="/stats", tags=["stats"])


@router.post("/heartbeat")
async def heartbeat() -> dict[str, bool]:
    await stats_service.incr_daily_access()
    return {"ok": True}
