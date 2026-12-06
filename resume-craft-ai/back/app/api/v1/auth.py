"""Auth endpoints: register, login, change password, forgot-password flow."""
from typing import Annotated

from fastapi import APIRouter, Body, Request, status

from app.core.config import settings
from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import UnauthorizedError, ValidationError
from app.core.http import request_meta
from app.core.security import hash_password, verify_password
from app.db.session import AsyncSessionLocal
from app.models import OperationType
from app.schemas.user import (
    AuthResponse,
    ForgotPasswordRequest,
    ForgotPasswordRequestResponse,
    ForgotPasswordResetRequest,
    ForgotPasswordResetResponse,
    ForgotPasswordVerifyRequest,
    ForgotPasswordVerifyResponse,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserRead,
)
from app.services import forgot_password_service, stats_service, user_service
from app.services.operation_log_service import log_operation_independent

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: DbSession, request: Request) -> AuthResponse:
    user, token = await user_service.register(db, payload)
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=OperationType.REGISTER,
        detail=f"register: {user.email}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    return AuthResponse(
        user=UserRead.model_validate(user),
        token=TokenResponse(
            access_token=token,
            expires_in=settings.access_token_expire_minutes * 60,
        ),
    )


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest, db: DbSession, request: Request) -> AuthResponse:
    user, token = await user_service.authenticate(
        db,
        email=payload.email,
        password=payload.password,
    )
    ip, ua, path = request_meta(request)
    op_type = OperationType.DEMO_LOGIN if user.is_demo else OperationType.LOGIN
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=user.id,
        operation_type=op_type,
        detail=f"login: {user.email}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    # Count demo-account usage in Redis (hot path, best-effort).
    if user.is_demo:
        await stats_service.incr_demo_login(user.id)
    return AuthResponse(
        user=UserRead.model_validate(user),
        token=TokenResponse(
            access_token=token,
            expires_in=settings.access_token_expire_minutes * 60,
        ),
    )


@router.get("/me", response_model=UserRead)
async def get_me(current_user: CurrentUser) -> UserRead:
    """返回当前登录用户的最新信息（含 plan / plan_expires）。

    用途：订阅开通成功后前端调用，立即刷新头像菜单里的「当前订阅」展示，
    无需重新登录。
    """
    return UserRead.model_validate(current_user)


@router.put("/password")
async def change_password(
    current_user: CurrentUser,
    db: DbSession,
    request: Request,
    old_password: Annotated[str, Body(embed=True)],
    new_password: Annotated[str, Body(embed=True)],
):
    """Authenticated user changes their own password."""
    if not verify_password(old_password, current_user.password_hash):
        raise UnauthorizedError("原密码不正确")
    if len(new_password) < 8:
        raise ValidationError("新密码长度至少需要 8 位")
    if old_password == new_password:
        raise ValidationError("新密码不能与原密码相同")
    current_user.password_hash = hash_password(new_password)
    await db.commit()
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=current_user.id,
        operation_type=OperationType.CHANGE_PASSWORD,
        detail=f"change_password: {current_user.email}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    return {"message": "密码修改成功"}


# ============================================================
# 2026-09-08：忘记密码 → 临时验证码流程（无邮箱/短信通道）
# ============================================================
#
# Step 1 — POST /auth/forgot-password/request
#   入参：{ email }
#   出参：{ expires_in, cooldown }
#   行为：
#     - 邮箱不存在时静默返回（防枚举），不写 Redis。
#     - 邮箱存在时生成 6 位数字验证码，TTL 5 分钟。
#     - 60 秒内重复申请 → 返回 cooldown 剩余秒数。
#
# Step 2 — POST /auth/forgot-password/verify
#   入参：{ email, code }
#   出参：{ reset_token, expires_in }
#   行为：
#     - 验证码错误/过期 → 401。
#     - 失败 5 次 → 清空验证码，要求重新申请。
#     - 通过 → 下发 5 分钟有效的 reset_token（JWT, purpose=password_reset）。
#
# Step 3 — POST /auth/forgot-password/reset
#   入参：{ reset_token, new_password }
#   出参：{ message }
#   行为：校验 token 有效 → 写入新密码 → 写操作日志 RESET_PASSWORD。
# ============================================================


@router.post("/forgot-password/request", response_model=ForgotPasswordRequestResponse)
async def forgot_password_request(
    payload: ForgotPasswordRequest,
    db: DbSession,
    request: Request,
) -> ForgotPasswordRequestResponse:
    """Step 1: 申请临时验证码（本地展示，无外部通道）。"""

    result = await forgot_password_service.request_code(db, email=payload.email)
    # 防枚举：邮箱是否存在都返回 200 + 同样的 expires_in；仅 cooldown 区分。
    # 当前未接通外部通道，验证码**直接返回给前端**，由弹窗展示给用户。
    # 后续接通邮箱/短信通道后，应移除 code 字段，仅由通道投递。
    return ForgotPasswordRequestResponse(
        expires_in=result.expires_in,
        cooldown=result.cooldown,
        code=result.code,
    )


@router.post("/forgot-password/verify", response_model=ForgotPasswordVerifyResponse)
async def forgot_password_verify(
    payload: ForgotPasswordVerifyRequest,
    db: DbSession,
) -> ForgotPasswordVerifyResponse:
    """Step 2: 校验验证码，颁发短期 reset_token。"""

    result = await forgot_password_service.verify_code(
        db, email=payload.email, code=payload.code
    )
    return ForgotPasswordVerifyResponse(
        reset_token=result.reset_token,
        expires_in=result.expires_in,
    )


@router.post("/forgot-password/reset", response_model=ForgotPasswordResetResponse)
async def forgot_password_reset(
    payload: ForgotPasswordResetRequest,
    db: DbSession,
    request: Request,
) -> ForgotPasswordResetResponse:
    """Step 3: 用 reset_token + 新密码完成重置。"""

    result = await forgot_password_service.reset_password(
        db, reset_token=payload.reset_token, new_password=payload.new_password
    )
    ip, ua, path = request_meta(request)
    await log_operation_independent(
        AsyncSessionLocal,
        user_id=result.user_id,
        operation_type=OperationType.RESET_PASSWORD,
        detail=f"reset_password: {result.email}",
        ip_address=ip,
        user_agent=ua,
        path=path,
    )
    return ForgotPasswordResetResponse()