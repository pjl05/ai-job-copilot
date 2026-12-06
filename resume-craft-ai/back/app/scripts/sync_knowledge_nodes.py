"""One-shot script: sync existing analyzed resumes into knowledge_nodes.

After the knowledge_nodes table is created (startup_migrations.py),
existing resumes that were already analyzed (have resume_sections)
need their sections backfilled into knowledge_nodes. New resumes
going forward are synced automatically in analysis_tasks.

Run:
  .venv\\Scripts\\python.exe -m app.scripts.sync_knowledge_nodes [--dry-run]

Idempotent: re-runnable; each run wipes & re-inserts per resume.
"""
from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select

from app.db.session import AsyncSessionLocal, engine
from app.models import Resume, ResumeStatus
from app.services.knowledge_node_service import sync_resume_to_knowledge


async def main(*, dry_run: bool) -> int:
    try:
        async with AsyncSessionLocal() as db:
            # 查所有已解析（有 sections）且未软删的简历。
            # status=PARSED 是分析完成后的稳态（ANALYZED 在当前流程未被设置）。
            rows = await db.scalars(
                select(Resume)
                .where(
                    Resume.status.in_([ResumeStatus.PARSED, ResumeStatus.ANALYZED]),
                    Resume.deleted_at.is_(None),
                )
                .order_by(Resume.created_at.asc())
            )
            resumes = list(rows)

            print(
                f"[sync_knowledge] found {len(resumes)} analyzed resume(s) "
                f"(dry_run={dry_run})"
            )

            total_inserted = 0
            skipped = 0
            for i, resume in enumerate(resumes, 1):
                if dry_run:
                    # 预览：查该简历的 sections 数量
                    from app.models import ResumeSection

                    secs = await db.scalars(
                        select(ResumeSection).where(ResumeSection.resume_id == resume.id)
                    )
                    count = len(list(secs))
                    print(
                        f"  [{i}/{len(resumes)}] resume={resume.id} "
                        f"would insert {count} node(s)"
                    )
                    total_inserted += count
                    continue

                inserted = await sync_resume_to_knowledge(db, resume_id=resume.id)
                if inserted == 0:
                    skipped += 1
                total_inserted += inserted
                print(
                    f"  [{i}/{len(resumes)}] resume={resume.id} inserted={inserted}"
                )

            print(
                f"[sync_knowledge] {'DRY RUN ' if dry_run else ''}done: "
                f"resumes={len(resumes)}, inserted={total_inserted}, skipped={skipped}"
            )
            return 0
    finally:
        # 显式关闭连接池，避免事件循环关闭后 aiomysql 连接 GC 时报 Event loop is closed。
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync existing resumes to knowledge_nodes")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview only, do not write",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main(dry_run=args.dry_run)))
