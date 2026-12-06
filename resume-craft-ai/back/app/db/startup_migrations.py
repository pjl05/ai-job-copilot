"""One-off DB migrations executed at app startup.

Uses raw SQL + conditional checks so reruns are safe.
"""
from __future__ import annotations

import logging

from sqlalchemy import text

from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)


async def _column_exists(conn, table: str, column: str) -> bool:
    row = await conn.execute(
        text(
            """
            SELECT COUNT(*) AS cnt
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = :table
              AND COLUMN_NAME = :column
            """
        ),
        {"table": table, "column": column},
    )
    cnt = row.scalar()
    return bool(cnt and cnt > 0)


async def _index_exists(conn, table: str, index_name: str) -> bool:
    row = await conn.execute(
        text(
            """
            SELECT COUNT(*) AS cnt
            FROM INFORMATION_SCHEMA.STATISTICS
            WHERE TABLE_SCHEMA = DATABASE()
              AND TABLE_NAME = :table
              AND INDEX_NAME = :index_name
            """
        ),
        {"table": table, "index_name": index_name},
    )
    cnt = row.scalar()
    return bool(cnt and cnt > 0)


async def _run_guided_v2_migration(conn) -> None:
    """执行 guided_sessions.state_json v1 → v2 迁移 SQL。

    来源：back/sql/0002_guided_directions_v2.sql。
    幂等：多次执行 no-op；失败抛错由 caller 捕获并降级。
    """
    import os

    sql_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        "sql",
        "0002_guided_directions_v2.sql",
    )
    with open(sql_path, "r", encoding="utf-8") as f:
        raw = f.read()

    # 去掉注释行 + 验证用的 SELECT（仅最后一段被 -- 注释），并按 `;` 切分。
    statements: list[str] = []
    buf: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.endswith(";"):
            stmt = "\n".join(buf).strip()
            # 去掉首尾的 `;` 和空行
            if stmt.endswith(";"):
                stmt = stmt[:-1].strip()
            if stmt:
                statements.append(stmt)
            buf = []

    if buf:
        tail = "\n".join(buf).strip().rstrip(";").strip()
        if tail:
            statements.append(tail)

    for stmt in statements:
        # 跳过 SET NAMES utf8mb4（每个 connection 自己会处理）
        s_low = stmt.lower().lstrip()
        if s_low.startswith("set names"):
            continue
        await conn.exec_driver_sql(stmt)


async def apply_startup_migrations() -> None:
    """Apply idempotent schema migrations at startup.

    Any ALTER here MUST be guarded so that re-running against an already
    migrated DB is a no-op.
    """
    try:
        async with AsyncSessionLocal() as db:
            conn = await db.connection()

            # Chat.resume_id — added to support per-resume filter of
            # region chats (avoids cross-resume history showing up when
            # the user switches resumes in the workspace canvas).
            #
            # NOTE: We intentionally do NOT add a FOREIGN KEY constraint.
            # `chats` and `resumes` tables often have divergent collations
            # (utf8mb4_unicode_ci vs utf8mb4_0900_ai_ci) which would cause
            # the ADD CONSTRAINT to fail with Illegal mix of collations.
            # The column itself + a plain secondary index is sufficient
            # for the per-resume filtering query pattern.
            has_resume_id = await _column_exists(conn, "chats", "resume_id")
            if not has_resume_id:
                await db.execute(
                    text("ALTER TABLE chats ADD COLUMN resume_id VARCHAR(32) NULL")
                )
                logger.info(
                    "startup migration: chats.resume_id column added"
                )
            has_idx = await _index_exists(conn, "chats", "ix_chats_resume_id")
            if not has_idx:
                await db.execute(
                    text(
                        "CREATE INDEX ix_chats_resume_id ON chats (resume_id)"
                    )
                )
                logger.info(
                    "startup migration: ix_chats_resume_id index added"
                )

            # users.is_trial —— 体验模式标记。通过邀请码注册的用户默认 True，
            # 受核心功能额度限制；管理员可在后台关闭以解除限制。
            has_is_trial = await _column_exists(conn, "users", "is_trial")
            if not has_is_trial:
                await db.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN is_trial TINYINT(1) NOT NULL DEFAULT 0"
                    )
                )
                logger.info("startup migration: users.is_trial column added")

            await db.commit()

            # guided_sessions 表：引导式「从0生成简历」会话持久化。
            # 幂等 CREATE TABLE IF NOT EXISTS（表已存在则为 no-op）。
            # 刻意不建外键：users/resumes 与本表可能 collation 不一致，
            # ADD CONSTRAINT 会整体回滚（见 project_memory 教训）；应用层
            # 已做归属校验，列 + 唯一约束 + 索引即可。
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS guided_sessions (
                        id VARCHAR(32) PRIMARY KEY,
                        user_id VARCHAR(32) NOT NULL,
                        current_node VARCHAR(32) NOT NULL DEFAULT 'STEP1_PROFILE',
                        state_json JSON NOT NULL,
                        active_resume_id VARCHAR(32) NULL,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        UNIQUE KEY uq_guided_sessions_user (user_id),
                        INDEX idx_guided_sessions_user_id (user_id),
                        INDEX idx_guided_sessions_active_resume_id (active_resume_id)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            logger.info("startup migration: guided_sessions table ensured")

            # resumes.deleted_at —— 简历回收站（软删除）字段。
            # 删除简历时只置时间戳，列表查询自动隐藏；7 天后由后台定时任务物理清除。
            has_deleted_at = await _column_exists(conn, "resumes", "deleted_at")
            if not has_deleted_at:
                await db.execute(
                    text(
                        "ALTER TABLE resumes ADD COLUMN deleted_at DATETIME NULL"
                    )
                )
                logger.info(
                    "startup migration: resumes.deleted_at column added"
                )
            has_deleted_idx = await _index_exists(
                conn, "resumes", "ix_resumes_deleted_at"
            )
            if not has_deleted_idx:
                await db.execute(
                    text(
                        "CREATE INDEX ix_resumes_deleted_at ON resumes (deleted_at)"
                    )
                )
                logger.info(
                    "startup migration: ix_resumes_deleted_at index added"
                )

            # 历史兼容字段，值已统一为独立 Resume.id；保留列名避免旧客户端
            # 与历史消息在同一次重构中被迫迁移。
            has_rv_chat = await _column_exists(
                conn, "chats", "resume_version_id"
            )
            if not has_rv_chat:
                await db.execute(
                    text(
                        "ALTER TABLE chats ADD COLUMN resume_version_id VARCHAR(32) NULL"
                    )
                )
                logger.info(
                    "startup migration: chats.resume_version_id column added"
                )
            has_rv_chat_idx = await _index_exists(
                conn, "chats", "ix_chats_resume_version_id"
            )
            if not has_rv_chat_idx:
                await db.execute(
                    text(
                        "CREATE INDEX ix_chats_resume_version_id ON chats (resume_version_id)"
                    )
                )
                logger.info(
                    "startup migration: ix_chats_resume_version_id index added"
                )

            # 历史兼容字段，值已统一为独立 Resume.id。不建 FK，应用层做归属校验。
            has_jm_rv = await _column_exists(
                conn, "job_matchings", "resume_version_id"
            )
            if not has_jm_rv:
                await db.execute(
                    text(
                        "ALTER TABLE job_matchings "
                        "ADD COLUMN resume_version_id VARCHAR(32) NULL"
                    )
                )
                logger.info(
                    "startup migration: job_matchings.resume_version_id column added"
                )
            has_jm_rv_idx = await _index_exists(
                conn, "job_matchings", "ix_job_matchings_resume_version_id"
            )
            if not has_jm_rv_idx:
                await db.execute(
                    text(
                        "CREATE INDEX ix_job_matchings_resume_version_id "
                        "ON job_matchings (resume_version_id)"
                    )
                )
                logger.info(
                    "startup migration: ix_job_matchings_resume_version_id index added"
                )

            # knowledge_nodes 表：个人知识库节点（简历自动提取 + 用户手动补充）。
            # 幂等 CREATE TABLE IF NOT EXISTS。
            # 刻意不建指向 resume_sections 的 FK（section 重解析时 id 会变，仅作软关联）；
            # user_id / source_resume_id 加 FK CASCADE（用户/简历物理清除时连带删节点）。
            # MySQL native ENUM 对应 source 列。
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS knowledge_nodes (
                        id VARCHAR(32) PRIMARY KEY,
                        user_id VARCHAR(32) NOT NULL,
                        source ENUM('resume','manual') NOT NULL DEFAULT 'manual',
                        source_resume_id VARCHAR(32) NULL,
                        source_section_id VARCHAR(32) NULL,
                        category VARCHAR(32) NOT NULL,
                        label VARCHAR(128) NOT NULL,
                        content TEXT NOT NULL,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        INDEX ix_knowledge_nodes_user_id (user_id),
                        INDEX ix_knowledge_nodes_source_resume (source_resume_id),
                        INDEX ix_knowledge_nodes_user_category (user_id, category),
                        CONSTRAINT fk_kn_user FOREIGN KEY (user_id)
                            REFERENCES users(id) ON DELETE CASCADE,
                        CONSTRAINT fk_kn_resume FOREIGN KEY (source_resume_id)
                            REFERENCES resumes(id) ON DELETE CASCADE
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            logger.info("startup migration: knowledge_nodes table ensured")

            # Canonical knowledge base v2.  Resume sections are evidence in
            # knowledge_entry_sources; only resolved knowledge_entries are
            # consumed by matching.  No cross-table FKs are used here so the
            # migration remains safe across legacy collation variants.
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS knowledge_entries (
                        id VARCHAR(32) PRIMARY KEY,
                        user_id VARCHAR(32) NOT NULL,
                        category VARCHAR(32) NOT NULL,
                        label VARCHAR(128) NOT NULL DEFAULT '',
                        content TEXT NOT NULL,
                        position_x INT NULL,
                        position_y INT NULL,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        INDEX ix_knowledge_entries_user_id (user_id),
                        INDEX ix_knowledge_entries_user_category (user_id, category)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS knowledge_entry_sources (
                        id VARCHAR(32) PRIMARY KEY,
                        entry_id VARCHAR(32) NOT NULL,
                        user_id VARCHAR(32) NOT NULL,
                        source_type VARCHAR(20) NOT NULL,
                        source_resume_id VARCHAR(32) NULL,
                        source_section_id VARCHAR(32) NULL,
                        original_content TEXT NOT NULL,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        INDEX ix_knowledge_entry_sources_user_id (user_id),
                        INDEX ix_knowledge_entry_sources_entry (entry_id),
                        INDEX ix_knowledge_entry_sources_resume (source_resume_id),
                        INDEX ix_knowledge_entry_sources_section (source_section_id)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS knowledge_conflicts (
                        id VARCHAR(32) PRIMARY KEY,
                        user_id VARCHAR(32) NOT NULL,
                        existing_entry_id VARCHAR(32) NOT NULL,
                        candidate_category VARCHAR(32) NOT NULL,
                        candidate_label VARCHAR(128) NOT NULL DEFAULT '',
                        candidate_content TEXT NOT NULL,
                        candidate_source_type VARCHAR(20) NOT NULL,
                        source_resume_id VARCHAR(32) NULL,
                        source_section_id VARCHAR(32) NULL,
                        similarity_score DOUBLE NOT NULL DEFAULT 0,
                        status VARCHAR(20) NOT NULL DEFAULT 'pending',
                        resolution VARCHAR(24) NULL,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        resolved_at DATETIME NULL,
                        INDEX ix_knowledge_conflicts_user_id (user_id),
                        INDEX ix_knowledge_conflicts_user_status (user_id, status),
                        INDEX ix_knowledge_conflicts_entry (existing_entry_id),
                        INDEX ix_knowledge_conflicts_resume (source_resume_id)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            logger.info("startup migration: canonical knowledge tables ensured")

            await db.commit()
            # 投递记录册 + 个人记录：幂等 CREATE TABLE IF NOT EXISTS。
            # FK 仅 review_notes → application_records CASCADE（删记录连带删个人记录）；
            # application_records 不加 FK（与 guided_sessions 同策略，避免
            # collation 不一致导致 ADD CONSTRAINT 失败），user_id / pack_id /
            # resume_id 仅普通索引，service 层校验归属。
            # review_notes.user_id 同样不加 FK，仅普通索引。
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS application_records (
                        id VARCHAR(32) PRIMARY KEY,
                        user_id VARCHAR(32) NOT NULL,
                        application_pack_id VARCHAR(32) NULL,
                        resume_id VARCHAR(32) NULL,
                        company_name VARCHAR(255) NOT NULL,
                        position_title VARCHAR(255) NOT NULL,
                        url VARCHAR(1024) NOT NULL,
                        status VARCHAR(20) NOT NULL DEFAULT '已投递',
                        result VARCHAR(20) NOT NULL DEFAULT '进行中',
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        INDEX ix_app_records_user_created (user_id, created_at),
                        INDEX ix_app_records_user_status (user_id, status),
                        INDEX ix_app_records_pack (application_pack_id)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS review_notes (
                        id VARCHAR(32) PRIMARY KEY,
                        application_record_id VARCHAR(32) NOT NULL,
                        user_id VARCHAR(32) NOT NULL,
                        category VARCHAR(20) NOT NULL,
                        title VARCHAR(255) NULL,
                        content TEXT NOT NULL,
                        note_time DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        INDEX ix_review_notes_record_time (application_record_id, note_time),
                        INDEX ix_review_notes_user (user_id),
                        CONSTRAINT fk_rn_record FOREIGN KEY (application_record_id)
                            REFERENCES application_records(id) ON DELETE CASCADE
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            logger.info(
                "startup migration: application_records + review_notes tables ensured"
            )
            await db.commit()

            # job_matchings.page_preference —— 简历页数偏好（one_page | two_pages_ok）。
            # 用户在新建匹配时声明，RESUME_GENERATE 阶段据此决定是否走自适应压缩管线。
            # 旧记录默认 one_page（迁移后旧行为升级为 1 页约束）。
            has_page_pref = await _column_exists(
                conn, "job_matchings", "page_preference"
            )
            if not has_page_pref:
                await db.execute(
                    text(
                        "ALTER TABLE job_matchings "
                        "ADD COLUMN page_preference VARCHAR(20) NOT NULL DEFAULT 'one_page'"
                    )
                )
                logger.info(
                    "startup migration: job_matchings.page_preference column added"
                )
            await db.commit()

            # 2026-08-28：付费订阅字段。3 列均幂等 ADD COLUMN。
            #   users.plan             套餐代号 free/9/19/29/49/99（默认 free）
            #   users.plan_expires     到期时间，月卡/周卡+30/+7；永久卡 NULL
            #   users.plan_activated_at 最近一次开通时间，便于后台追溯
            for col, ddl in (
                ("plan", "ALTER TABLE users ADD COLUMN plan VARCHAR(16) NOT NULL DEFAULT 'free'"),
                ("plan_expires", "ALTER TABLE users ADD COLUMN plan_expires DATETIME NULL"),
                ("plan_activated_at", "ALTER TABLE users ADD COLUMN plan_activated_at DATETIME NULL"),
            ):
                if not await _column_exists(conn, "users", col):
                    await db.execute(text(ddl))
                    logger.info("startup migration: users.%s column added", col)
            await db.commit()

            # 2026-09-03：trial 档一次性标记。
            #   users.has_used_trial_plan：是否已购买过 trial 档，
            #   用于订阅弹窗对该用户永久隐藏 trial 档。admin reset_user_plan
            #   不会清这个字段，避免「假订单被清后又能 1 元体验一次」。
            has_used_trial = await _column_exists(
                conn, "users", "has_used_trial_plan"
            )
            if not has_used_trial:
                await db.execute(
                    text(
                        "ALTER TABLE users "
                        "ADD COLUMN has_used_trial_plan TINYINT(1) NOT NULL DEFAULT 0"
                    )
                )
                logger.info(
                    "startup migration: users.has_used_trial_plan column added"
                )
            await db.commit()

            # 2026-08-28：订阅工单表（subscription_orders，无审核版本）。
            # 幂等 CREATE TABLE IF NOT EXISTS。
            #   - order_no：用户填写的闲鱼订单号，UNIQUE 索引做幂等
            #   - plan：套餐代号（free/9/19/29/49/99），提交时固定写入
            #   - status：始终 'approved'（提交即开通）
            #   - email / user_id：提交时已绑定（service 层校验邮箱已注册）
            # 不建 FK：与 guided_sessions 同策略，避免 collation 不一致导致
            #   ADD CONSTRAINT 失败；user_id 仅普通索引。
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS subscription_orders (
                        id VARCHAR(32) PRIMARY KEY,
                        email VARCHAR(255) NOT NULL,
                        user_id VARCHAR(32) NOT NULL,
                        plan VARCHAR(16) NOT NULL,
                        order_no VARCHAR(128) NOT NULL,
                        status VARCHAR(16) NOT NULL DEFAULT 'approved',
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        UNIQUE KEY uq_subscription_orders_order_no (order_no),
                        INDEX ix_subscription_orders_user_id (user_id),
                        INDEX ix_subscription_orders_created (created_at)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            logger.info(
                "startup migration: subscription_orders table ensured"
            )
            await db.commit()

            # 2026-08-28：兼容旧表。如果 subscription_orders 是上一版（带 reject_reason /
            # reviewer_id / reviewed_at / user_id 可空），尝试把这些列删掉，使其与
            # 当前 ORM 模型对齐。失败则忽略（不影响启动）。
            for col, ddl in (
                ("reject_reason", "ALTER TABLE subscription_orders DROP COLUMN reject_reason"),
                ("reviewer_id", "ALTER TABLE subscription_orders DROP COLUMN reviewer_id"),
                ("reviewed_at", "ALTER TABLE subscription_orders DROP COLUMN reviewed_at"),
            ):
                if await _column_exists(conn, "subscription_orders", col):
                    try:
                        await db.execute(text(ddl))
                        logger.info(
                            "startup migration: subscription_orders.%s dropped", col
                        )
                    except Exception as e:  # noqa: BLE001
                        logger.warning(
                            "startup migration: drop subscription_orders.%s failed: %s",
                            col,
                            e,
                        )
            # user_id NOT NULL 修正：旧表 user_id 可能为 NULL。
            try:
                await db.execute(
                    text(
                        "ALTER TABLE subscription_orders "
                        "MODIFY COLUMN user_id VARCHAR(32) NOT NULL"
                    )
                )
                logger.info(
                    "startup migration: subscription_orders.user_id set NOT NULL"
                )
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "startup migration: subscription_orders.user_id NOT NULL failed: %s",
                    e,
                )
            await db.commit()

            # 2026-09-03：订单号简化为后 6 位数字 → 必须把 order_no 的 UNIQUE
            # 改为 (user_id, order_no) 联合唯一，否则不同用户末 6 位撞车。
            #
            # 1) 新联合索引不存在 → ADD UNIQUE (user_id, order_no)
            # 2) 旧单列索引 uq_subscription_orders_order_no 仍存在 → DROP
            # 注：DROP 可能因为重复 order_no 失败（不同用户撞车），按 warning 处理。
            try:
                has_user_order_idx = await _index_exists(
                    conn,
                    "subscription_orders",
                    "uq_subscription_orders_user_order",
                )
                if not has_user_order_idx:
                    await db.execute(
                        text(
                            "ALTER TABLE subscription_orders "
                            "ADD UNIQUE KEY uq_subscription_orders_user_order "
                            "(user_id, order_no)"
                        )
                    )
                    logger.info(
                        "startup migration: subscription_orders "
                        "uq_subscription_orders_user_order added"
                    )
                has_old_idx = await _index_exists(
                    conn,
                    "subscription_orders",
                    "uq_subscription_orders_order_no",
                )
                if has_old_idx:
                    try:
                        await db.execute(
                            text(
                                "ALTER TABLE subscription_orders "
                                "DROP INDEX uq_subscription_orders_order_no"
                            )
                        )
                        logger.info(
                            "startup migration: subscription_orders "
                            "uq_subscription_orders_order_no dropped"
                        )
                    except Exception as e:  # noqa: BLE001
                        logger.warning(
                            "startup migration: drop old "
                            "uq_subscription_orders_order_no failed: %s",
                            e,
                        )
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "startup migration: subscription_orders user_order "
                    "unique migration failed (continuing): %s",
                    e,
                )
            await db.commit()

            # 2026-09-08：用户反馈 / 反馈圈 —— DDL 已迁移至
            #   back/sql/2026-09-08-feedbacks.sql
            # 生产环境请手动执行该 SQL 文件；本地开发也可以继续依赖启动时自动迁移，
            # 因此这里保留一份幂等的 CREATE TABLE IF NOT EXISTS 作为兜底（重复执行是 no-op）。
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS feedbacks (
                        id VARCHAR(32) PRIMARY KEY,
                        user_id VARCHAR(32) NOT NULL,
                        user_email VARCHAR(255) NOT NULL,
                        content TEXT NOT NULL,
                        images TEXT NOT NULL,
                        status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
                        reply TEXT NULL,
                        reward VARCHAR(255) NULL,
                        replied_by_admin_id VARCHAR(32) NULL,
                        replied_at DATETIME NULL,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        INDEX ix_feedbacks_user_id (user_id),
                        INDEX ix_feedbacks_status (status),
                        INDEX ix_feedbacks_created_at (created_at),
                        CONSTRAINT fk_feedbacks_admin FOREIGN KEY (replied_by_admin_id)
                            REFERENCES users(id) ON DELETE SET NULL
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            logger.info("startup migration: feedbacks table ensured")
            await db.commit()

            # 简历模板：后台维护元数据/样式，渲染器由应用代码白名单提供。
            await db.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS resume_templates (
                        id VARCHAR(32) PRIMARY KEY,
                        code VARCHAR(64) NOT NULL,
                        name VARCHAR(100) NOT NULL,
                        description TEXT NULL,
                        category VARCHAR(32) NOT NULL DEFAULT 'general',
                        renderer_key VARCHAR(64) NOT NULL DEFAULT 'classic_single',
                        config_json JSON NOT NULL,
                        thumbnail_key VARCHAR(512) NULL,
                        thumbnail_url VARCHAR(1024) NULL,
                        status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
                        is_default TINYINT(1) NOT NULL DEFAULT 0,
                        sort_order INT NOT NULL DEFAULT 0,
                        supports_photo TINYINT(1) NOT NULL DEFAULT 1,
                        version INT NOT NULL DEFAULT 1,
                        created_by VARCHAR(32) NULL,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                        UNIQUE KEY uq_resume_templates_code (code),
                        INDEX ix_resume_templates_status (status),
                        INDEX ix_resume_templates_default (is_default)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                    """
                )
            )
            for column_name, ddl in (
                ("template_id", "VARCHAR(32) NULL"),
                ("template_version", "INT NULL"),
                ("template_snapshot_json", "JSON NULL"),
            ):
                if not await _column_exists(conn, "resumes", column_name):
                    await db.execute(text(f"ALTER TABLE resumes ADD COLUMN {column_name} {ddl}"))
            if not await _index_exists(conn, "resumes", "ix_resumes_template_id"):
                await db.execute(text("CREATE INDEX ix_resumes_template_id ON resumes (template_id)"))
            await db.commit()
            logger.info("startup migration: resume templates ensured")

            # guided_sessions.state_json — 方向梳理 schema v2 迁移。
            # 幂等：脚本内每条 UPDATE 都用 JSON_TYPE/JSON_EXTRACT 判空后写入；
            # service 层 get_or_create_session 也会再次兜底（应用级 v2 迁移）。
            try:
                await _run_guided_v2_migration(conn)
                await db.commit()
                logger.info(
                    "startup migration: guided_directions v2 applied"
                )
            except Exception as e:  # noqa: BLE001
                logger.warning(
                    "startup migration: guided_directions v2 failed "
                    "(service layer will retry on first session load): %s",
                    e,
                )
    except Exception as e:  # noqa: BLE001
        # Failures here are non-fatal: the app can still work; the filter
        # at the service layer just degrades slightly.
        logger.warning("startup migration failed (continuing): %s", e)
