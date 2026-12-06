"""Run DB migrations synchronously for the current env.

Useful when the running backend hasn't been restarted since the last
schema change and an urgent one-shot migration is needed.

Run:
  .venv\\Scripts\\python.exe -m app.db.run_sync_migrations
"""
from __future__ import annotations

import sys
from urllib.parse import urlparse

import pymysql

from app.core.config import get_settings


def _col_exists(cur, database: str, table: str, column: str) -> bool:
    cur.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = %s
          AND TABLE_NAME = %s
          AND COLUMN_NAME = %s
        """,
        (database, table, column),
    )
    row = cur.fetchone()
    cnt = row["cnt"] if isinstance(row, dict) else (row[0] if row else 0)
    return bool(cnt and cnt > 0)


def _idx_exists(cur, database: str, table: str, index: str) -> bool:
    cur.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM INFORMATION_SCHEMA.STATISTICS
        WHERE TABLE_SCHEMA = %s
          AND TABLE_NAME = %s
          AND INDEX_NAME = %s
        """,
        (database, table, index),
    )
    row = cur.fetchone()
    cnt = row["cnt"] if isinstance(row, dict) else (row[0] if row else 0)
    return bool(cnt and cnt > 0)


def main() -> int:
    settings = get_settings()
    raw = settings.database_url_sync
    parsed = urlparse(raw)
    if parsed.scheme != "mysql+pymysql":
        print(
            f"[run_sync_migrations] unsupported scheme: {parsed.scheme}",
            file=sys.stderr,
        )
        return 2

    user = parsed.username or "root"
    password = parsed.password or ""
    host = parsed.hostname or "localhost"
    port = parsed.port or 3306
    database = parsed.path.lstrip("/")
    if not database:
        print(
            "[run_sync_migrations] no database specified in DATABASE_URL_SYNC",
            file=sys.stderr,
        )
        return 2

    print(
        f"[run_sync_migrations] connecting {user}@{host}:{port}/{database}"
    )
    conn = pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )
    try:
        with conn.cursor() as cur:
            # --- chats.resume_id + index (no FK — collation-safe) ---
            if not _col_exists(cur, database, "chats", "resume_id"):
                print("[run_sync_migrations] ADD COLUMN chats.resume_id ...")
                cur.execute(
                    "ALTER TABLE chats ADD COLUMN resume_id VARCHAR(32) NULL"
                )
                print("[run_sync_migrations]   -> column added")
            else:
                print(
                    "[run_sync_migrations] chats.resume_id column already exists"
                )

            if not _idx_exists(
                cur, database, "chats", "ix_chats_resume_id"
            ):
                print(
                    "[run_sync_migrations] CREATE INDEX ix_chats_resume_id ..."
                )
                cur.execute(
                    "CREATE INDEX ix_chats_resume_id ON chats (resume_id)"
                )
                print("[run_sync_migrations]   -> index added")
            else:
                print(
                    "[run_sync_migrations] ix_chats_resume_id index already exists"
                )

            # --- application_packs.generation_method + screenshot_keys + 索引 ---
            # 2026-08-17 双路径生成网申包：方式A（上传截图识别）/方式B（自动生成）。
            # generation_method 记录生成方式（'auto' | 'screenshots'），旧包默认 'auto'。
            # screenshot_keys 存方式A 上传的 OSS keys（方式B 为 NULL）。
            if not _col_exists(
                cur, database, "application_packs", "generation_method"
            ):
                print(
                    "[run_sync_migrations] ADD COLUMN application_packs.generation_method ..."
                )
                cur.execute(
                    "ALTER TABLE application_packs "
                    "ADD COLUMN generation_method VARCHAR(20) NOT NULL DEFAULT 'auto'"
                )
                print("[run_sync_migrations]   -> column added")
            else:
                print(
                    "[run_sync_migrations] application_packs.generation_method column already exists"
                )

            if not _col_exists(
                cur, database, "application_packs", "screenshot_keys"
            ):
                print(
                    "[run_sync_migrations] ADD COLUMN application_packs.screenshot_keys ..."
                )
                cur.execute(
                    "ALTER TABLE application_packs "
                    "ADD COLUMN screenshot_keys JSON NULL"
                )
                print("[run_sync_migrations]   -> column added")
            else:
                print(
                    "[run_sync_migrations] application_packs.screenshot_keys column already exists"
                )

            if not _idx_exists(
                cur,
                database,
                "application_packs",
                "ix_application_packs_status_method",
            ):
                print(
                    "[run_sync_migrations] CREATE INDEX ix_application_packs_status_method ..."
                )
                cur.execute(
                    "CREATE INDEX ix_application_packs_status_method "
                    "ON application_packs (status, generation_method)"
                )
                print("[run_sync_migrations]   -> index added")
            else:
                print(
                    "[run_sync_migrations] ix_application_packs_status_method index already exists"
                )

        conn.commit()
        print("[run_sync_migrations] done — all migrations applied.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
