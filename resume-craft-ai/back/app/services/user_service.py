"""User domain service: registration, login, profile."""
import secrets
import string
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    ConflictError,
    InvalidInviteCodeError,
    UnauthorizedError,
    ValidationError,
)
from app.core.security import create_access_token, hash_password, verify_password
from app.models import InviteCode, InviteCodeStatus, User
from app.schemas.user import RegisterRequest

_ALPHABET = string.ascii_lowercase + string.digits


def _new_user_id() -> str:
    return "u_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


async def get_by_email(db: AsyncSession, email: str) -> User | None:
    return await db.scalar(select(User).where(User.email == email.lower()))


async def _claim_invite_code(
    db: AsyncSession, *, code: str
) -> InviteCode:
    """Look up the invite code, lock the row, and validate it.

    Must be called inside the same transaction as the user creation.
    Uses SELECT ... FOR UPDATE so two concurrent registrations with the
    same code can't both see status=UNUSED and both succeed — the second
    one will block on the row lock, then re-read status=USED and bail.

    2026-08-27：注册流程不再强制邀请码。本函数保留，供未来按 invite_code
    自动开通体验模式时复用。
    """
    invite = await db.scalar(
        select(InviteCode).where(InviteCode.code == code).with_for_update()
    )
    if invite is None:
        raise InvalidInviteCodeError("邀请码无效或已被使用")
    if invite.status != InviteCodeStatus.UNUSED.value:
        raise InvalidInviteCodeError("邀请码无效或已被使用")

    # Mark consumed. Caller's commit will persist both this and the new user.
    invite.status = InviteCodeStatus.USED.value
    invite.used_by_user_id = None  # set by caller after user is created
    invite.used_at = datetime.now(timezone.utc)
    return invite


def _token_extra(user: User) -> dict:
    """构造 token 的 extra 字段：plan + is_trial + is_demo + plan_activated_at_ts。

    2026-09-04 v4：trial plan 过期判断改为"激活后 24h 窗口"。
    token 里写入 plan_activated_at_ts（用户激活时刻的 unix 时间戳，秒），
    QuotaMiddleware 比较 time.time() - ts < 86400 来判定过期。
    两端都用 time.time() / .timestamp()，时区一致（都是 epoch 秒）。
    """
    extra: dict = {
        "plan": user.plan or "free",
        "is_trial": bool(user.is_trial),
        "is_demo": bool(user.is_demo),
    }
    # plan_activated_at 可能是 None（从未开通过订阅）或 datetime；
    # 序列化为 unix 时间戳（秒）。
    activated = getattr(user, "plan_activated_at", None)
    if activated is not None:
        try:
            # 防御性：naive datetime 在 .timestamp() 时会被当作本地时间，
            # 这里我们调用方都期望 epoch UTC，所以传 timezone.utc 避免歧义。
            from datetime import timezone
            if activated.tzinfo is None:
                ts = activated.replace(tzinfo=timezone.utc).timestamp()
            else:
                ts = activated.timestamp()
            extra["plan_activated_at_ts"] = ts
        except Exception:
            # 防御性：极少数非 datetime 类型时跳过
            pass
    return extra


async def register(db: AsyncSession, payload: RegisterRequest) -> tuple[User, str]:
    if not payload.email:
        raise ValidationError("email is required")

    # 1) Email uniqueness check (no lock needed; UNIQUE index handles it).
    existing = await get_by_email(db, payload.email)
    if existing:
        raise ConflictError("email already registered")

    # 2) 2026-09-03：放开注册（无邀请码），所有新用户默认进入体验模式
    #    （is_trial=True）。体验额度用完后用户必须订阅才能继续使用。
    #    具体额度见 app.core.trial_quota：
    #      resume_upload=1, guided_generate=1, analysis_message=2, matching_jd=0。

    # 3) Create the user. Single insert + commit, no invite code row to update.
    user = User(
        id=_new_user_id(),
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        is_trial=True,  # 默认进入体验模式
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        raise ConflictError("user already exists") from e
    await db.refresh(user)

    token = create_access_token(user.id, extra=_token_extra(user))
    return user, token


async def authenticate(
    db: AsyncSession,
    *,
    email: str,
    password: str,
) -> tuple[User, str]:
    """登录认证。"""
    if not email:
        raise ValidationError("email is required")

    user = await get_by_email(db, email)
    if user is None or not user.password_hash or not verify_password(password, user.password_hash):
        raise UnauthorizedError("invalid credentials")
    if not user.is_active:
        raise UnauthorizedError("account disabled")

    token = create_access_token(user.id, extra=_token_extra(user))
    return user, token
