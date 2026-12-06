from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: EmailStr
    # quota state is exposed via response headers (x-quota-used, x-quota-limit)
    # set by the QuotaMiddleware — see app/core/quota.py. Not in the body
    # because the source of truth is Redis, not the User row.
    is_active: bool
    is_demo: bool
    # 2026-08-24：体验模式（邀请码注册）。体验模式下受核心功能额度限制。
    is_trial: bool = False
    # 2026-08-04：=True 时前端路由守卫强制跳 /onboarding/profile 完成必填信息。
    must_complete_profile: bool = True
    created_at: datetime
    # 2026-09-04：登录/注册响应里带上当前订阅信息，前端头像下拉直接展示档位
    # 和剩余天数，无需再调一次接口。free 用户 plan='free' / plan_expires=None。
    plan: str = "free"
    plan_expires: datetime | None = None
    plan_activated_at: datetime | None = None


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=64)
    # 2026-08-27：放开注册，不再强制邀请码。字段保留为可选项，方便后续
    # 重新启用「邀请码注册=体验模式」时不需要前端再次发版。
    # 注意：不要在这里加 min_length。前端即便不传邀请码也会送空字符串 ""，
    # 而 Pydantic 的 min_length 对空串照样报错（422 string_too_short），
    # 造成「空 invite_code 触发必填校验」的假象。
    invite_code: str | None = Field(
        default=None,
        max_length=32,
        description="Optional. Reserved for future invite-only registration.",
    )


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class AuthResponse(BaseModel):
    user: UserRead
    token: TokenResponse


# ============================================================
# 2026-09-08：忘记密码（无邮箱/短信通道，本地临时验证码方案）
# ============================================================
# 流程：
#   1) POST /auth/forgot-password/request  → 填邮箱，后端生成 6 位数字验证码，
#      写入 Redis（key=forgot_password:code:{email}, TTL=300s）。
#      无论邮箱是否存在均返回 200 + expires_in，防止账号枚举。
#   2) 前端拿到响应后展示验证码给用户（目前无外部通道，只能"当面给"），
#      用户在 5 分钟内提交 POST /auth/forgot-password/verify 携带 email + code，
#      校验通过后下发短期 reset_token（JWT, purpose=password_reset, 5 分钟有效）。
#   3) 前端带 reset_token + new_password 调 POST /auth/forgot-password/reset，
#      后端校验 token 后写入新密码，并清理 Redis 中的验证码记录。
# 安全：
#   - 验证码单次使用（verify 成功后立即 DEL Redis key）。
#   - 验证码校验次数限制 5 次（Redis 计数器，超限清空验证码）。
#   - 同一邮箱 60 秒内只能申请一次新验证码（防刷）。
# ============================================================


class ForgotPasswordRequest(BaseModel):
    """Step 1: 申请临时验证码。"""

    email: EmailStr


class ForgotPasswordRequestResponse(BaseModel):
    """Step 1 返回：包含有效期（秒），便于前端做倒计时。"""

    # 始终返回成功，不暴露邮箱是否存在。
    # expires_in：验证码有效期，单位秒（固定 300）。
    expires_in: int
    # 重发冷却时间：同一邮箱距上次申请不足 cooldown 时返回剩余秒数，
    # 让前端可以显示"X 秒后可重新获取"。
    cooldown: int = 0
    # 2026-09-08：无外部通道（邮箱/短信）时，验证码**直接展示在弹窗里**。
    # 当邮箱不存在（防枚举静默返回）或处于冷却期时，code 为空字符串。
    # 该字段仅用于"当面给用户"的内部场景；接通真实通道后必须删除此字段。
    code: str = ""


class ForgotPasswordVerifyRequest(BaseModel):
    """Step 2: 校验验证码，获取 reset_token。"""

    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ForgotPasswordVerifyResponse(BaseModel):
    """Step 2 返回：reset_token 用于 Step 3 重置密码。"""

    reset_token: str
    expires_in: int  # reset_token 的有效期，单位秒


class ForgotPasswordResetRequest(BaseModel):
    """Step 3: 重置密码。"""

    reset_token: str
    new_password: str = Field(min_length=8, max_length=64)


class ForgotPasswordResetResponse(BaseModel):
    """Step 3 返回。"""

    message: str = "密码重置成功，请使用新密码登录"
