"""调试用：检查数据库中 trial plan 用户的 plan_expires 实际值。
2026-09-03 修复 trial_quota 时区比较 bug 时配合使用。
"""
from app.db.session import session_factory  # 如果没有就改用 sessionmaker
from sqlalchemy import text


def main():
    with session_factory() as s:
        r = s.execute(text(
            "SELECT id, email, plan, plan_expires, plan_activated_at "
            "FROM users WHERE plan IS NOT NULL AND plan != 'free' "
            "ORDER BY id DESC LIMIT 10"
        ))
        print("=== USERS with non-free plan ===")
        for row in r:
            print(row)
        print()
        r = s.execute(text(
            "SELECT id, user_id, plan, order_no, status, plan_expires, created_at "
            "FROM subscription_orders ORDER BY id DESC LIMIT 10"
        ))
        print("=== SUBSCRIPTION_ORDERS (latest 10) ===")
        for row in r:
            print(row)


if __name__ == "__main__":
    main()
