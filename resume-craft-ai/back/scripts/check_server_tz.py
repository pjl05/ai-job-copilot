"""服务器诊断脚本：检查 trial_quota.py 是否部署了新代码 + 服务器时区。
2026-09-03 上传简历 500 错误的诊断用。

执行方式（服务器上）：
    cd /path/to/project/back
    python scripts/check_server_tz.py
"""
import sys
import time
from datetime import datetime, timezone


def main():
    print("=" * 60)
    print("服务器诊断 1：检查 trial_quota.py 部署的代码版本")
    print("=" * 60)
    try:
        from app.core import trial_quota
        src = open(trial_quota.__file__, encoding="utf-8").read()
        # 关键修复标记
        has_fix = "_ensure_utc_aware" in src
        has_old = "if expires <= now:" in src and "expires_utc" not in src
        print(f"trial_quota.py 路径: {trial_quota.__file__}")
        print(f"包含 _ensure_utc_aware helper: {has_fix}")
        print(f"残留旧代码（if expires <= now）: {has_old}")
        if has_fix and not has_old:
            print("✅ 代码已是最新修复版本")
        elif has_old:
            print("❌ 部署的是旧代码！需要重新部署 + 清 .pyc 缓存")
        else:
            print("⚠️ 状态异常，建议手动检查文件内容")
    except Exception as e:
        print(f"❌ 加载 trial_quota 失败: {e}")

    print()
    print("=" * 60)
    print("服务器诊断 2：检查 Python 系统时区")
    print("=" * 60)
    now_utc = datetime.now(timezone.utc)
    now_local = datetime.now()
    print(f"UTC 时间:        {now_utc.isoformat()}")
    print(f"Local 时间(naive): {now_local.isoformat()}")
    print(f"Local 是否带时区: {now_local.tzinfo is not None}")
    offset_seconds = time.localtime().tm_gmtoff
    offset_hours = offset_seconds / 3600
    print(f"系统时区偏移:    UTC{'+' if offset_hours >= 0 else ''}{offset_hours:g} "
          f"({offset_seconds} 秒)")
    print(f"time.tzname:     {time.tzname}")
    if abs(offset_hours - 8) < 0.01:
        print("✅ 服务器是上海/北京时区（UTC+8）")
    elif abs(offset_hours) < 0.01:
        print("⚠️ 服务器是 UTC 时区")
    else:
        print(f"⚠️ 服务器时区偏移异常: UTC{offset_hours:+g}")

    print()
    print("=" * 60)
    print("服务器诊断 3：检查 trial plan 用户的 plan_expires 是否带时区")
    print("=" * 60)
    print("连接到数据库查询 trial plan 用户...")
    try:
        from app.db.session import session_factory
        from sqlalchemy import text
        with session_factory() as s:
            r = s.execute(text(
                "SELECT id, email, plan, plan_expires "
                "FROM users WHERE plan = 'trial' LIMIT 5"
            ))
            count = 0
            for row in r:
                count += 1
                print(f"  user_id={row[0]}, email={row[1]}, "
                      f"plan={row[2]}, plan_expires={row[3]} "
                      f"(tzinfo={row[3].tzinfo if row[3] else None})")
            if count == 0:
                print("  （无 trial plan 用户）")
    except Exception as e:
        print(f"❌ 数据库查询失败: {e}")

    print()
    print("=" * 60)
    print("服务器诊断 4：检查当前进程是否加载了过期缓存（__pycache__）")
    print("=" * 60)
    import subprocess
    try:
        result = subprocess.run(
            ["find", ".", "-name", "__pycache__", "-type", "d"],
            capture_output=True, text=True, timeout=10
        )
        pyc_count = len([l for l in result.stdout.split("\n") if l.strip()])
        print(f"找到 {pyc_count} 个 __pycache__ 目录")
        if pyc_count > 0:
            print("⚠️ 建议执行以下命令清理缓存：")
            print("    find . -name __pycache__ -type d -exec rm -rf {} +")
            print("    find . -name '*.pyc' -delete")
            print("然后重启 uvicorn")
    except Exception as e:
        print(f"无法执行 find: {e}")


if __name__ == "__main__":
    main()
