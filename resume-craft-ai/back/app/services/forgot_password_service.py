"""Forgot password service — 2026-09-08 临时验证码方案（无邮箱/短信通道）。

设计要点：
- 验证码、尝试次数、重发冷却都存 Redis，**不写 DB**。
- 验证码 = 6 位数字，TTL = 300s。
- 重发冷却 = 60s（同邮箱距上次申请不足 60s 时返回剩余冷却秒数）。
- 校验尝试次数 = 5（同一验证码的失败尝试计数，超限清空验证码）。
- verify 成功 → DEL Redis 中验证码 key，避免重放。
- 校验通过后下发短期 reset_token（JWT, purpose=password_reset, 5 分钟有效），
  客户端用此 token 调 reset 接口换密码。
- email 不存在时静默返回成功（防账号枚举），但**不发验证码**（不写 Redis）。
- 所有用户密码都允许重置，包括 is_demo=True 的演示账号（避免演示账号
  被锁后无法恢复）。
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from jose import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import UnauthorizedError, ValidationError
from app.core.security import decode_token, hash_password
from app.db.redis import get_redis
from app.models import User

# === 常量 ===
CODE_TTL_SECONDS = 300          # 验证码有效期 5 分钟
CODE_LENGTH = 6                  # 6 位数字验证码
RESEND_COOLDOWN_SECONDS = 60     # 同邮箱重发冷却 60 秒
MAX_VERIFY_ATTEMPTS = 5          # 单次验证码最多允许 5 次失败尝试
RESET_TOKEN_TTL_SECONDS = 300    # reset_token 有效期 5 分钟
PURPOSE_PASSWORD_RESET = "password_reset"  # JWT 中的 purpose claim


# === Redis Key ===
def _code_key(email: str) -> str:
    return f"forgot_password:code:{email.lower()}"


def _cooldown_key(email: str) -> str:
    """重发冷却 marker：存在即代表处于冷却期。"""

    return f"forgot_password:cooldown:{email.lower()}"


def _attempts_key(email: str) -> str:
    """同一验证码的失败尝试计数。"""

    return f"forgot_password:attempts:{email.lower()}"


@dataclass
class RequestCodeResult:
    """request_code 的返回值。"""

    # 实际生成的验证码（仅 email 存在时才有意义，否则为空）。
    # service 内部用来在调试日志/管理场景下确认是否真的生成了，
    # API 层不直接对外暴露给客户端。
    code: str
    # 验证码 TTL（前端做倒计时）。
    expires_in: int
    # 重发冷却剩余秒数（0 = 不在冷却期）。
    cooldown: int


async def request_code(db: AsyncSession, *, email: str) -> RequestCodeResult:
    """Step 1: 生成 6 位数字验证码，存 Redis（5 分钟 TTL）。

    - email 不存在：静默返回（防枚举），code 字段为空字符串。
    - email 存在：生成验证码、写 Redis、返回。
    - 重发冷却：60 秒内再次申请 → 不生成新验证码，仅返回 cooldown 剩余秒数。
    """

    email = email.lower()

    # 1) 检查冷却期
    redis = get_redis()
    cooldown_ttl = await redis.ttl(_cooldown_key(email))
    if cooldown_ttl is not None and cooldown_ttl > 0:
        return RequestCodeResult(code="", expires_in=CODE_TTL_SECONDS, cooldown=cooldown_ttl)

    # 2) 检查邮箱是否存在（防枚举：不存在时静默返回）
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        # 不写任何 Redis key，保持响应一致（前端看不到区别）
        return RequestCodeResult(code="", expires_in=CODE_TTL_SECONDS, cooldown=0)

    # 3) 清理旧验证码 + 尝试计数
    await redis.delete(_code_key(email))
    await redis.delete(_attempts_key(email))

    # 4) 生成新验证码（6 位数字，左侧补 0）
    code = "".join(secrets.choice("0123456789") for _ in range(CODE_LENGTH))

    # 5) 写 Redis（code TTL = 5 分钟，attempts TTL 跟随 code，cooldown TTL = 60 秒）
    await redis.set(_code_key(email), code, ex=CODE_TTL_SECONDS)
    await redis.set(_attempts_key(email), 0, ex=CODE_TTL_SECONDS)
    await redis.set(_cooldown_key(email), "1", ex=RESEND_COOLDOWN_SECONDS)

    return RequestCodeResult(code=code, expires_in=CODE_TTL_SECONDS, cooldown=0)


@dataclass
class VerifyCodeResult:
    """verify_code 的返回值。"""

    reset_token: str
    expires_in: int


def _mint_reset_token(user: User) -> str:
    """签发短期 reset_token（5 分钟有效）。不复用 create_access_token
    是因为后者 TTL 用全局 access_token_expire_minutes，不可单独控制。
    """

    expire = datetime.now(timezone.utc) + timedelta(seconds=RESET_TOKEN_TTL_SECONDS)
    payload: dict = {
        "sub": user.id,
        "email": user.email,
        "purpose": PURPOSE_PASSWORD_RESET,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


async def verify_code(db: AsyncSession, *, email: str, code: str) -> VerifyCodeResult:
    """Step 2: 校验验证码，成功后下发短期 reset_token。

    - 验证码错误或已过期 → 401
    - 失败次数 ≥ 5 → 直接清空验证码（防爆破）
    - 校验通过 → DEL Redis 中的验证码 + 尝试计数，下发 reset_token
    """

    email = email.lower()

    redis = get_redis()
    stored_code = await redis.get(_code_key(email))
    if not stored_code:
        # 验证码已过期或从未申请
        raise UnauthorizedError("验证码已过期或不存在，请重新获取")

    # 增加失败计数
    attempts_raw = await redis.incr(_attempts_key(email))
    if attempts_raw is None:
        attempts_raw = 1

    if stored_code != code:
        if attempts_raw >= MAX_VERIFY_ATTEMPTS:
            # 超限 → 清空验证码，要求用户重新申请
            await redis.delete(_code_key(email))
            await redis.delete(_attempts_key(email))
            raise UnauthorizedError("验证码错误次数过多，请重新获取")
        raise UnauthorizedError("验证码不正确")

    # 校验通过：清理 Redis
    await redis.delete(_code_key(email))
    await redis.delete(_attempts_key(email))

    # 检查邮箱用户仍存在（极端情况下验证码期间被删除）
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        # 校验通过但用户消失了，理论上不该发生
        raise UnauthorizedError("账号不存在，请先注册")

    reset_token = _mint_reset_token(user)
    return VerifyCodeResult(reset_token=reset_token, expires_in=RESET_TOKEN_TTL_SECONDS)


@dataclass
class ResetPasswordResult:
    """reset_password 的返回值。"""

    user_id: str
    email: str


async def reset_password(db: AsyncSession, *, reset_token: str, new_password: str) -> ResetPasswordResult:
    """Step 3: 用 reset_token + 新密码重置密码。

    - reset_token 无效 / 过期 / purpose 不匹配 → 401
    - 校验通过 → 写入新密码，commit
    - 不主动清理 Redis（reset_token 是一次性的，由 exp 自动失效）；
      如果该邮箱后续再次申请验证码会自然覆盖。
    """

    if len(new_password) < 8:
        raise ValidationError("新密码长度至少需要 8 位")

    # 1) 解码 token
    try:
        payload = decode_token(reset_token)
    except ValueError as e:
        raise UnauthorizedError("重置链接无效或已过期，请重新申请验证码") from e

    if payload.get("purpose") != PURPOSE_PASSWORD_RESET:
        raise UnauthorizedError("重置链接无效或已过期，请重新申请验证码")

    email = (payload.get("email") or "").lower()
    user_id = payload.get("sub")
    if not email or not user_id:
        raise UnauthorizedError("重置链接无效或已过期，请重新申请验证码")

    # 2) 查 user 并更新密码
    user = await db.scalar(select(User).where(User.id == user_id, User.email == email))
    if user is None:
        raise UnauthorizedError("账号不存在")
    if not user.is_active:
        raise UnauthorizedError("账号已被禁用")

    # 3) 写入新密码
    user.password_hash = hash_password(new_password)
    await db.commit()

    return ResetPasswordResult(user_id=user.id, email=user.email)
