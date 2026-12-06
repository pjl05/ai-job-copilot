"""诊断脚本：检查 trial plan 用户的额度状态
2026-09-04：用户反映"购买 1 元档后上传简历仍说额度不够"

本地运行：
    cd D:\\person_ai_projects\\FRESUME\\back
    $env:PYTHONPATH = "."
    .venv\\Scripts\\python.exe scripts/debug_trial_plan.py
"""
import asyncio
import sys
from datetime import datetime


async def diagnose_one(uid: str, s, User, check_trial_quota, _has_paid_plan):
    user = await s.get(User, uid)
    if user is None:
        print(f"  user_id={uid} 不存在")
        return
    print(f"\n--- user_id={uid}, email={user.email} ---")
    print(f"  plan              = {user.plan!r}")
    print(f"  is_trial          = {user.is_trial}")
    print(f"  plan_expires      = {user.plan_expires!r} "
          f"(tzinfo={user.plan_expires.tzinfo if user.plan_expires else None})")
    print(f"  plan_activated_at = {user.plan_activated_at!r} "
          f"(tzinfo={user.plan_activated_at.tzinfo if user.plan_activated_at else None})")
    print(f"  has_used_trial_plan = {user.has_used_trial_plan}")
    if user.plan_activated_at:
        activated_date = user.plan_activated_at.strftime("%Y%m%d")
        today_date = datetime.now().strftime("%Y%m%d")
        print(f"  activated_date strftime = {activated_date!r}")
        print(f"  today_date strftime     = {today_date!r}")
        print(f"  is_same_day             = {activated_date == today_date}")
    print()
    print("  模拟 check_trial_quota 流程：")
    print(f"    _has_paid_plan(user) = {_has_paid_plan(user)}")
    result = await check_trial_quota(s, user_id=uid, kind='resume_upload')
    print(f"    check_trial_quota(resume_upload) = {result!r}")
    if result is None:
        print(f"    ✅ 应该允许上传")
    else:
        print(f"    ❌ 会被拒绝：code={result[0]}, msg={result[1][:50]}")


async def main_async():
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import text
    from app.models import User
    from app.core.trial_quota import check_trial_quota, _has_paid_plan

    async with AsyncSessionLocal() as session:
        s = session
        # 找所有 trial plan 用户
        r = await s.execute(text(
            "SELECT id FROM users WHERE plan = 'trial' LIMIT 10"
        ))
        uids = [row[0] for row in r]
        if not uids:
            print("=== 没有 plan='trial' 的用户 ===")
            print("\n=== 顺便看看最近开通过的用户 ===")
            r = await s.execute(text(
                "SELECT id, email, plan, is_trial, plan_activated_at, has_used_trial_plan "
                "FROM users "
                "WHERE plan_activated_at IS NOT NULL "
                "ORDER BY plan_activated_at DESC LIMIT 5"
            ))
            for row in r:
                print(f"  id={row[0]}, email={row[1]}, plan={row[2]!r}, "
                      f"is_trial={row[3]}, plan_activated_at={row[4]}, "
                      f"has_used_trial_plan={row[5]}")
            return
        print(f"=== 找到 {len(uids)} 个 trial plan 用户 ===")
        for uid in uids:
            await diagnose_one(uid, s, User, check_trial_quota, _has_paid_plan)


def main():
    try:
        asyncio.run(main_async())
    except Exception as e:
        print(f"\n❌ 执行出错：{e}", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
