"""幂等执行 job_matchings_jd_text.sql 迁移。

放宽 job_image_key 为可空，支持纯文本 JD 输入（Phase C）。
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymysql  # noqa: E402

from app.core.config import settings  # noqa: E402

SQLS: list[str] = [
    "ALTER TABLE job_matchings MODIFY COLUMN job_image_key VARCHAR(512) NULL",
]


def main() -> int:
    url = urlparse(settings.database_url_sync)
    db = (url.path or "/resumedna").lstrip("/")
    conn = pymysql.connect(
        host=url.hostname or "localhost",
        port=url.port or 3306,
        user=url.username,
        password=url.password or "",
        database=db,
        charset="utf8mb4",
        autocommit=True,
    )
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA=%s AND TABLE_NAME='job_matchings' "
            "AND COLUMN_NAME='job_image_key'",
            (db,),
        )
        print(f"[before] job_image_key IS_NULLABLE = {cur.fetchone()}")

        for sql in SQLS:
            try:
                cur.execute(sql)
                print(f"  OK   | {sql}")
            except pymysql.err.OperationalError as e:
                print(f"  SKIP/FAIL | {sql} -> {e}")
                raise

        cur.execute(
            "SELECT IS_NULLABLE FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA=%s AND TABLE_NAME='job_matchings' "
            "AND COLUMN_NAME='job_image_key'",
            (db,),
        )
        print(f"[after]  job_image_key IS_NULLABLE = {cur.fetchone()}")
        print("Migration done.")
    finally:
        cur.close()
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
