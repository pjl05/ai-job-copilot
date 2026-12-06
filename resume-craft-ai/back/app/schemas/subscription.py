"""Pydantic schemas for subscription endpoints (2026-09-03, trial + 后6位订单号)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

# 路径段允许的档位代号。Literal 用于 OpenAPI 文档与校验。
PlanLiteral = Literal["free", "trial", "9", "19", "99"]


class SubmitOrderRequest(BaseModel):
    email: EmailStr = Field(..., description="用户 FResume 注册邮箱（必须已注册）")
    plan: Literal["trial", "9", "19", "99"] = Field(
        ...,
        description="套餐代号：trial=1元当天体验 / 9=体验周卡 / 19=标准月卡 / 99=永久服务",
    )
    # 2026-09-03：订单号简化为后 6 位数字。提交时仅保留数字 + 截断末 6 位。
    order_no: str = Field(
        ...,
        min_length=6,
        max_length=128,
        pattern=r"^[\d\s]+$",
        description="闲鱼订单号（取后 6 位数字）",
    )


class OrderRead(BaseModel):
    id: str
    email: str
    user_id: str
    plan: str
    order_no: str
    status: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class SubmitOrderResponse(BaseModel):
    order_id: str
    plan: str
    plan_expires: datetime | None
    message: str = "开通成功，套餐已立即生效"


class UserPlanStatus(BaseModel):
    email: str
    has_account: bool
    plan: str
    plan_expires: datetime | None
    plan_activated_at: datetime | None
    orders: list[OrderRead] = []


class SubscribedUserRead(BaseModel):
    """admin 列表中的已开通用户。"""

    id: str
    email: str
    plan: str
    plan_expires: datetime | None
    plan_activated_at: datetime | None
    is_active: bool

    class Config:
        from_attributes = True


class ResetPlanResponse(BaseModel):
    user_id: str
    email: str
    plan: str
    message: str = "套餐已重置为 free"