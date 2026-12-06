"""幂等执行 chats_add_region.sql 迁移。

逐条执行 ALTER 语句，遇到"列/索引已存在"(1060/1061)自动跳过，
其他错误抛出。用于修复 region chat 创建时
"Column 'section_id' cannot be null" 的 500 错误。

用法（在 back/ 目录下）：
    .venv\\Scripts\\python.exe scripts\\run_migration_chats.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

# 让脚本能 import app.core.config
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymysql  # noqa: E402

from app.core.config import settings  # noqa: E402

# chats_add_region.sql 的语句（去掉注释，逐条拆开）
SQLS: list[str] = [
    "ALTER TABLE chats ADD COLUMN region_id VARCHAR(64) NULL",
    "ALTER TABLE chats ADD COLUMN region_type VARCHAR(32) NULL",
    "ALTER TABLE chats ADD COLUMN region_type_label VARCHAR(64) NULL",
    "ALTER TABLE chats ADD COLUMN region_snapshot_json JSON NULL",
    "ALTER TABLE chats ADD COLUMN region_archived_at DATETIME NULL",
    "ALTER TABLE chats MODIFY COLUMN section_id VARCHAR(32) NULL",
    "ALTER TABLE chats ADD INDEX idx_chats_region (user_id, region_id)",
    "ALTER TABLE chats ADD INDEX idx_chats_archived_user (user_id, region_archived_at)",
]

# MySQL error code
ER_DUP_FIELDNAME = 1060  # Duplicate column name
ER_DUP_KEYNAME = 1061  # Duplicate key name


def main() -> int:
    url = urlparse(settings.database_url_sync)
    conn = pymysql.connect(
        host=url.hostname or "localhost",
        port=url.port or 3306,
        user=url.username,
        password=url.password or "",
        database=(url.path or "/resumedna").lstrip("/"),
        charset="utf8mb4",
        autocommit=True,
    )
    cur = conn.cursor()
    try:
        # 先打印当前 chats 表结构，便于确认
        cur.execute("SHOW COLUMNS FROM chats")
        cols = [r[0] for r in cur.fetchall()]
        print(f"[before] chats columns: {cols}")

        for sql in SQLS:
            try:
                cur.execute(sql)
                print(f"  OK   | {sql}")
            except pymysql.err.OperationalError as e:
                code = e.args[0]
                if code in (ER_DUP_FIELDNAME, ER_DUP_KEYNAME):
                    print(f"  SKIP | {sql}  (already exists, code={code})")
                else:
                    print(f"  FAIL | {sql}  -> {e}")
                    raise

        # 打印迁移后结构
        cur.execute("SHOW COLUMNS FROM chats")
        cols_after = [r[0] for r in cur.fetchall()]
        print(f"[after]  chats columns: {cols_after}")

        # 确认 section_id 已改为 nullable
        cur.execute(
            "SELECT IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = 'chats' AND COLUMN_NAME = 'section_id'",
            ((url.path or "/resumedna").lstrip("/"),),
        )
        row = cur.fetchone()
        if row:
            print(f"[verify] section_id IS_NULLABLE = {row[0]}")
        print("Migration done.")
    finally:
        cur.close()
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
