"""Subscription API endpoints — 2026-09-03 (trial 档 + 后6位订单号).

无审核流程：用户提交即生效套餐。

公开接口：
  POST /api/v1/subscription/submit            邮箱+订单号+档位 → 立即开通
  GET  /api/v1/subscription/status            查询某邮箱当前 plan
  GET  /api/v1/subscription/plans             返回某邮箱可见的套餐列表（trial 一次性隐藏）

admin 接口：
  GET  /api/v1/subscription/admin/users       列已开通用户
  POST /api/v1/subscription/admin/users/:id/reset-plan  重置为 free（处理假订单）
"""
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.core.deps import CurrentAdmin, CurrentUser, DbSession
from app.core.feature_quota import list_daily_usage
from app.schemas.subscription import (
    OrderRead,
    ResetPlanResponse,
    SubmitOrderRequest,
    SubmitOrderResponse,
    SubscribedUserRead,
    UserPlanStatus,
)
from app.services import subscription_service

router = APIRouter(prefix="/subscription", tags=["subscription"])


# ===== 公开接口 =====

@router.post("/submit", response_model=SubmitOrderResponse)
async def submit_order(
    payload: SubmitOrderRequest,
    db: DbSession,
) -> SubmitOrderResponse:
    """提交订单号 + 档位 → 立即开通套餐（无需审核）。

    2026-09-03 调整：
      - 订单号改为后 6 位数字（payload 已做 min/max length 校验）
      - trial 档每个用户仅可购买 1 次（service 层守护）
    """
    order = await subscription_service.submit_order(
        db,
        email=payload.email,
        plan=payload.plan,
        order_no=payload.order_no,
    )
    plan_expires = subscription_service.compute_plan_expires(order.plan)
    return SubmitOrderResponse(
        order_id=order.id,
        plan=order.plan,
        plan_expires=plan_expires,
    )


@router.get("/status", response_model=UserPlanStatus)
async def get_status(
    db: DbSession,
    email: Annotated[str, Query(..., description="用户 FResume 注册邮箱")],
) -> UserPlanStatus:
    info = await subscription_service.get_user_status(db, email=email)
    return UserPlanStatus(
        email=info["email"],
        has_account=info["has_account"],
        plan=info["plan"],
        plan_expires=info["plan_expires"],
        plan_activated_at=info["plan_activated_at"],
        orders=[OrderRead.model_validate(o) for o in info["orders"]],
    )


@router.get("/plans")
async def get_plans(
    db: DbSession,
    email: Annotated[str, Query(..., description="用户 FResume 注册邮箱")],
) -> dict[str, Any]:
    """返回某邮箱可见的套餐列表。

    - 邮箱未注册 → 返回全部套餐（供提前浏览）
    - 邮箱已注册且已使用过 trial 档 → 隐藏 trial 档
    - 含当前 plan / plan_expires，前端用于标记「已开通」状态
    """
    return await subscription_service.list_available_plans(db, email=email)


# ===== 当前用户使用情况 =====

@router.get("/usage")
async def get_my_usage(
    db: DbSession,
    current_user: CurrentUser,
) -> dict[str, Any]:
    """当前登录用户各功能的当日使用情况（「查看使用情况」弹窗）。

    - 付费档（trial/9/19/99）：返回 feature_quota 日额度 used/limit（mode=daily）
    - free / 过期用户：返回 trial_quota 累计额度（mode=total），匹配类 limit=0
    - llm：LLM 全局调用当日 used/limit（与 QuotaMiddleware 同源）
    """
    return await list_daily_usage(db, user_id=current_user.id)


# ===== admin 接口（手动核对 + 假订单重置） =====

@router.get("/admin/users", response_model=list[SubscribedUserRead])
async def list_subscribed_users(
    db: DbSession,
    current_admin: CurrentAdmin,
    plan: Annotated[
        str | None,
        Query(description="trial=1元体验 / 9=体验周卡 / 19=标准月卡 / 99=永久服务"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[SubscribedUserRead]:
    """admin 列已开通套餐的用户（plan != 'free'）。"""
    users = await subscription_service.list_subscribed_users(
        db, plan_filter=plan, limit=limit
    )
    return [SubscribedUserRead.model_validate(u) for u in users]


@router.post("/admin/users/{user_id}/reset-plan", response_model=ResetPlanResponse)
async def reset_user_plan(
    user_id: str,
    db: DbSession,
    current_admin: CurrentAdmin,
) -> ResetPlanResponse:
    """admin 手动把某用户套餐重置为 free（用于发现假订单时回退）。

    同时清空 plan_expires / plan_activated_at。
    注意：has_used_trial_plan 不会被清空（trial 档一次性标记）。
    """
    user = await subscription_service.reset_user_plan(db, user_id=user_id)
    return ResetPlanResponse(
        user_id=user.id,
        email=user.email,
        plan=user.plan or "free",
        message=f"套餐已重置为 free（原档位：{user.plan}）",
    )