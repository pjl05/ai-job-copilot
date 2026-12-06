"""Admin endpoints: user management, invite code management, announcements, statistics."""
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Request, status
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentAdmin, DbSession
from app.core.http import request_meta
from app.core.security import create_access_token, hash_password
from app.db.session import AsyncSessionLocal
from app.models import (
    Announcement,
    AnnouncementCategory,
    AnnouncementStatus,
    InviteCode,
    InviteCodeStatus,
    JobMatching,
    JobMatchingStatus,
    OperationLog,
    OperationType,
    Resume,
    User,
    UserRole,
    InterviewGuide,
)
from app.schemas.user import TokenResponse
from app.services import stats_service
from app.services.operation_log_service import log_operation_independent

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/login")
async def admin_login(
    email: Annotated[str, Body(embed=True)],
    password: Annotated[str, Body(embed=True)],
    db: DbSession,
) -> TokenResponse:
    from app.core.security import verify_password

    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_admin:
        from app.core.exceptions import UnauthorizedError

        raise UnauthorizedError("invalid credentials")
    if not verify_password(password, user.password_hash):
        from app.core.exceptions import UnauthorizedError

        raise UnauthorizedError("invalid credentials")
    token = create_access_token(user.id)
    return TokenResponse(
        access_token=token,
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.put("/password")
async def admin_change_password(
    current_admin: CurrentAdmin,
    db: DbSession,
    old_password: Annotated[str, Body(embed=True)],
    new_password: Annotated[str, Body(embed=True)],
):
    from app.core.security import verify_password

    if not verify_password(old_password, current_admin.password_hash):
        from app.core.exceptions import UnauthorizedError

        raise UnauthorizedError("incorrect password")
    current_admin.password_hash = hash_password(new_password)
    await db.commit()
    return {"message": "password updated successfully"}


@router.get("/users")
async def list_users(
    current_admin: CurrentAdmin,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None),
    status_filter: str | None = Query(None),
):
    query = select(User)
    if search:
        query = query.where(User.email.contains(search))
    if status_filter:
        if status_filter == "active":
            query = query.where(User.is_active.is_(True))
        elif status_filter == "inactive":
            query = query.where(User.is_active.is_(False))
    query = query.order_by(User.created_at.desc())
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    offset = (page - 1) * page_size
    users = await db.scalars(query.offset(offset).limit(page_size))
    return {
        "items": [
            {
                "id": u.id,
                "email": u.email,
                "role": u.role,
                "is_active": u.is_active,
                "is_demo": u.is_demo,
                "is_trial": u.is_trial,
                "created_at": u.created_at.isoformat(),
                "updated_at": u.updated_at.isoformat(),
            }
            for u in users.all()
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/users/{user_id}")
async def get_user_detail(
    current_admin: CurrentAdmin,
    db: DbSession,
    user_id: str,
    request: Request,
):
    user = await db.get(User, user_id)
    if user is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("user not found")

    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=current_admin.id,
        operation_type=OperationType.ADMIN_VIEW_USER,
        detail=f"viewed user_id={user_id}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )

    resume_count = await db.scalar(
        select(func.count()).where(Resume.user_id == user_id)
    )
    matching_count = await db.scalar(
        select(func.count()).where(JobMatching.user_id == user_id)
    )
    guide_count = await db.scalar(
        select(func.count()).where(InterviewGuide.user_id == user_id)
    )

    recent_resumes = await db.scalars(
        select(Resume)
        .where(Resume.user_id == user_id)
        .order_by(Resume.created_at.desc())
        .limit(5)
    )
    recent_matchings = await db.scalars(
        select(JobMatching)
        .where(JobMatching.user_id == user_id)
        .order_by(JobMatching.created_at.desc())
        .limit(5)
    )
    recent_guides = await db.scalars(
        select(InterviewGuide)
        .where(InterviewGuide.user_id == user_id)
        .order_by(InterviewGuide.created_at.desc())
        .limit(5)
    )
    logs = await db.scalars(
        select(OperationLog)
        .where(OperationLog.user_id == user_id)
        .order_by(OperationLog.created_at.desc())
        .limit(20)
    )

    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "role": user.role,
            "is_active": user.is_active,
            "is_demo": user.is_demo,
            "is_trial": user.is_trial,
            "created_at": user.created_at.isoformat(),
            "updated_at": user.updated_at.isoformat(),
        },
        "stats": {
            "resume_count": resume_count,
            "matching_count": matching_count,
            "guide_count": guide_count,
        },
        "recent_resumes": [
            {
                "id": r.id,
                "file_name": r.file_url or r.file_key,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in recent_resumes.all()
        ],
        "recent_matchings": [
            {
                "id": m.id,
                "status": m.status,
                "created_at": m.created_at.isoformat(),
            }
            for m in recent_matchings.all()
        ],
        "recent_guides": [
            {
                "id": g.id,
                "status": g.status,
                "created_at": g.created_at.isoformat(),
            }
            for g in recent_guides.all()
        ],
        "logs": [
            {
                "id": l.id,
                "operation_type": l.operation_type,
                "detail": l.detail,
                "ip_address": l.ip_address,
                "created_at": l.created_at.isoformat(),
            }
            for l in logs.all()
        ],
    }


@router.put("/users/{user_id}/password")
async def update_user_password(
    current_admin: CurrentAdmin,
    db: DbSession,
    user_id: str,
    new_password: Annotated[str, Body(embed=True)],
):
    user = await db.get(User, user_id)
    if user is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("user not found")
    user.password_hash = hash_password(new_password)
    await db.commit()
    return {"message": "password updated successfully"}


@router.put("/users/{user_id}/status")
async def update_user_status(
    current_admin: CurrentAdmin,
    db: DbSession,
    user_id: str,
    is_active: Annotated[bool, Body(embed=True)],
):
    user = await db.get(User, user_id)
    if user is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("user not found")
    user.is_active = is_active
    await db.commit()
    return {"message": "status updated successfully"}


@router.put("/users/{user_id}/trial")
async def update_user_trial(
    current_admin: CurrentAdmin,
    db: DbSession,
    user_id: str,
    is_trial: Annotated[bool, Body(embed=True)],
):
    """开关用户的体验模式（关闭即解除核心功能额度限制）。"""
    user = await db.get(User, user_id)
    if user is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("user not found")
    user.is_trial = is_trial
    await db.commit()
    return {"message": "trial status updated successfully"}


@router.get("/invite-codes")
async def list_invite_codes(
    current_admin: CurrentAdmin,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None),
    status_filter: str | None = Query(None),
):
    query = select(InviteCode)
    if search:
        query = query.where(InviteCode.code.contains(search))
    if status_filter:
        query = query.where(InviteCode.status == status_filter)
    query = query.order_by(InviteCode.created_at.desc())
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    offset = (page - 1) * page_size
    codes = await db.scalars(query.offset(offset).limit(page_size))
    return {
        "items": [
            {
                "id": c.id,
                "code": c.code,
                "status": c.status,
                "used_by_user_id": c.used_by_user_id,
                "used_at": c.used_at.isoformat() if c.used_at else None,
                "note": c.note,
                "created_at": c.created_at.isoformat(),
            }
            for c in codes.all()
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/invite-codes")
async def generate_invite_codes(
    current_admin: CurrentAdmin,
    db: DbSession,
    count: Annotated[int, Body(embed=True, ge=1, le=100)],
    note: Annotated[str | None, Body(embed=True)] = None,
):
    import uuid

    now = datetime.now()
    codes = []
    for _ in range(count):
        code = InviteCode(
            id=str(uuid.uuid4()).replace("-", "")[:32],
            code=str(uuid.uuid4()).replace("-", "")[:8].upper(),
            note=note,
            status=InviteCodeStatus.UNUSED.value,
        )
        codes.append(code)
        db.add(code)
    await db.commit()
    return {
        "items": [
            {
                "id": c.id,
                "code": c.code,
                "status": c.status,
                "note": c.note,
                "created_at": now.isoformat(),
            }
            for c in codes
        ],
        "count": count,
    }


@router.put("/invite-codes/{code_id}/status")
async def update_invite_code_status(
    current_admin: CurrentAdmin,
    db: DbSession,
    code_id: str,
    status: Annotated[str, Body(embed=True)],
):
    code = await db.get(InviteCode, code_id)
    if code is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("invite code not found")
    code.status = status
    await db.commit()
    return {"message": "status updated successfully"}


@router.get("/announcements")
async def list_announcements(
    current_admin: CurrentAdmin,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    search: str | None = Query(None),
    category_filter: str | None = Query(None),
    status_filter: str | None = Query(None),
):
    query = select(Announcement)
    if search:
        query = query.where(Announcement.title.contains(search))
    if category_filter:
        query = query.where(Announcement.category == category_filter)
    if status_filter:
        query = query.where(Announcement.status == status_filter)
    query = query.order_by(Announcement.created_at.desc())
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    offset = (page - 1) * page_size
    announcements = await db.scalars(query.offset(offset).limit(page_size))
    return {
        "items": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "category": a.category,
                "status": a.status,
                "publish_time": a.publish_time.isoformat() if a.publish_time else None,
                "created_at": a.created_at.isoformat(),
                "updated_at": a.updated_at.isoformat(),
            }
            for a in announcements.all()
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/announcements", status_code=status.HTTP_201_CREATED)
async def create_announcement(
    current_admin: CurrentAdmin,
    db: DbSession,
    title: Annotated[str, Body(embed=True)],
    content: Annotated[str, Body(embed=True)],
    category: Annotated[str, Body(embed=True)],
    status: Annotated[str, Body(embed=True)],
    publish_time: Annotated[datetime | None, Body(embed=True)] = None,
):
    import uuid

    announcement = Announcement(
        id=str(uuid.uuid4()).replace("-", "")[:32],
        title=title,
        content=content,
        category=category,
        status=status,
        publish_time=publish_time,
    )
    db.add(announcement)
    await db.commit()
    return {
        "id": announcement.id,
        "title": announcement.title,
        "content": announcement.content,
        "category": announcement.category,
        "status": announcement.status,
        "publish_time": announcement.publish_time.isoformat() if announcement.publish_time else None,
        "created_at": announcement.created_at.isoformat(),
    }


@router.put("/announcements/{announcement_id}")
async def update_announcement(
    current_admin: CurrentAdmin,
    db: DbSession,
    announcement_id: str,
    title: Annotated[str | None, Body(embed=True)] = None,
    content: Annotated[str | None, Body(embed=True)] = None,
    category: Annotated[str | None, Body(embed=True)] = None,
    status: Annotated[str | None, Body(embed=True)] = None,
    publish_time: Annotated[datetime | None, Body(embed=True)] = None,
):
    announcement = await db.get(Announcement, announcement_id)
    if announcement is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("announcement not found")
    if title is not None:
        announcement.title = title
    if content is not None:
        announcement.content = content
    if category is not None:
        announcement.category = category
    if status is not None:
        announcement.status = status
    if publish_time is not None:
        announcement.publish_time = publish_time
    await db.commit()
    return {"message": "announcement updated successfully"}


@router.delete("/announcements/{announcement_id}")
async def delete_announcement(
    current_admin: CurrentAdmin,
    db: DbSession,
    announcement_id: str,
):
    announcement = await db.get(Announcement, announcement_id)
    if announcement is None:
        from app.core.exceptions import NotFoundError

        raise NotFoundError("announcement not found")
    await db.delete(announcement)
    await db.commit()
    return {"message": "announcement deleted successfully"}


@router.get("/statistics")
async def get_statistics(
    current_admin: CurrentAdmin,
    db: DbSession,
):
    now = datetime.now()
    seven_days_ago = now - timedelta(days=7)

    total_users = await db.scalar(select(func.count(User.id)))
    today_new_users = await db.scalar(
        select(func.count(User.id)).where(User.created_at >= now.replace(hour=0, minute=0, second=0))
    )
    active_users = await db.scalar(
        select(func.count(User.id)).where(User.is_active.is_(True))
    )

    total_resumes = await db.scalar(select(func.count(Resume.id)))
    total_matchings = await db.scalar(select(func.count(JobMatching.id)))
    total_guides = await db.scalar(select(func.count(InterviewGuide.id)))

    week_user_growth = []
    for i in range(7):
        day_start = (seven_days_ago + timedelta(days=i)).replace(hour=0, minute=0, second=0)
        day_end = (seven_days_ago + timedelta(days=i + 1)).replace(hour=0, minute=0, second=0)
        count = await db.scalar(
            select(func.count(User.id)).where(and_(User.created_at >= day_start, User.created_at < day_end))
        )
        week_user_growth.append({
            "date": day_start.strftime("%Y-%m-%d"),
            "count": count,
        })

    invite_used_count = await db.scalar(
        select(func.count(InviteCode.id)).where(InviteCode.status == InviteCodeStatus.USED.value)
    )
    invite_unused_count = await db.scalar(
        select(func.count(InviteCode.id)).where(InviteCode.status == InviteCodeStatus.UNUSED.value)
    )
    invite_disabled_count = await db.scalar(
        select(func.count(InviteCode.id)).where(InviteCode.status == InviteCodeStatus.DISABLED.value)
    )

    return {
        "users": {
            "total": total_users,
            "today_new": today_new_users,
            "active": active_users,
            "week_growth": week_user_growth,
        },
        "usage": {
            "total_resumes": total_resumes,
            "total_matchings": total_matchings,
            "total_guides": total_guides,
        },
        "invite_codes": {
            "used": invite_used_count,
            "unused": invite_unused_count,
            "disabled": invite_disabled_count,
        },
    }


# ------------------------------------------------------------------
# Operation logs (audit trail) + access stats
# ------------------------------------------------------------------

@router.get("/operation-logs")
async def list_operation_logs(
    current_admin: CurrentAdmin,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user_id: str | None = Query(None, description="Filter by user id; 'anonymous' for unauthenticated actions"),
    operation_type: str | None = Query(None),
    date_from: datetime | None = Query(None),
    date_to: datetime | None = Query(None),
):
    """Paginated, filterable audit log. Left-joins users so each row
    carries the actor's email (NULL for anonymous rows)."""
    base = select(OperationLog, User.email).outerjoin(User, OperationLog.user_id == User.id)
    if user_id:
        if user_id == "anonymous":
            base = base.where(OperationLog.user_id.is_(None))
        else:
            base = base.where(OperationLog.user_id == user_id)
    if operation_type:
        base = base.where(OperationLog.operation_type == operation_type)
    if date_from:
        base = base.where(OperationLog.created_at >= date_from)
    if date_to:
        base = base.where(OperationLog.created_at < date_to)

    total = await db.scalar(select(func.count()).select_from(base.subquery()))
    offset = (page - 1) * page_size
    rows = await db.execute(
        base.order_by(OperationLog.created_at.desc()).offset(offset).limit(page_size)
    )
    items = [
        {
            "id": log.id,
            "user_id": log.user_id,
            "user_email": email,
            "operation_type": log.operation_type,
            "detail": log.detail,
            "ip_address": log.ip_address,
            "user_agent": log.user_agent,
            "path": log.path,
            "created_at": log.created_at.isoformat(),
        }
        for log, email in rows.all()
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/operation-logs/types")
async def list_operation_types(
    current_admin: CurrentAdmin,
):
    """Return the enum of operation types for the frontend filter dropdown."""
    return {"items": [t.value for t in OperationType]}


@router.get("/stats/today")
async def get_today_stats(
    current_admin: CurrentAdmin,
):
    """Real-time today snapshot from Redis (page views, demo logins, demo unique users)."""
    return await stats_service.get_today_stats()


@router.get("/stats/daily")
async def get_daily_stats(
    current_admin: CurrentAdmin,
    db: DbSession,
    days: int = Query(30, ge=1, le=90),
):
    """Last N days of daily stats (oldest first). Triggers lazy backfill
    from Redis for recent days; today's row is overlaid with live Redis values."""
    return {"items": await stats_service.get_daily_stats(db, days=days)}