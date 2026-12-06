-- ============================================================================
-- Migration 0003: resume_versions.parent_version_id —— 简历库多级枝状隶属
-- ----------------------------------------------------------------------------
-- 目标：
--   给 resume_versions 表加一个 nullable 的 parent_version_id 字段，建立
--   简历版本之间的派生关系，使简历库画板能按「upload resume → v1 → v2 → ...」
--   的枝状结构渲染与连线。
--
-- 字段语义：
--   NULL       = 第一级，基于源上传简历生成（仍是 MATCH_GENERATED）
--   非 NULL    = 派生于另一条 MATCH_GENERATED 版本（Phase 2 写值）
--
-- 兼容性：
--   本迁移 IDEMPOTENT：
--     - 列不存在 → ADD COLUMN；列已存在 → 跳过
--     - 索引不存在 → CREATE INDEX；索引已存在 → 跳过
--   不锁大表：ADD COLUMN + CREATE INDEX 在 InnoDB 下均为 INSTANT/INPLACE。
--
-- 执行方式：
--   1. 生产环境可手动执行本文件（mysql 客户端 / Navicat / DBeaver 等）；
--   2. 本地开发也可由 startup_migrations.py 中的 _column_exists /
--      _index_exists 守卫在应用启动时自动迁移。
--
-- 回滚：
--   ALTER TABLE resume_versions DROP INDEX ix_resume_versions_parent_version;
--   ALTER TABLE resume_versions DROP COLUMN parent_version_id;
--   ALTER TABLE resume_versions DROP FOREIGN KEY fk_resume_versions_parent;
--   （外键是可选的，详见下方 Step 3 注释）
-- ============================================================================

SET NAMES utf8mb4;


-- ----------------------------------------------------------------------------
-- Step 1: 加 parent_version_id 列（仅在不存在时）
-- ----------------------------------------------------------------------------
-- VARCHAR(32) 与现有 version_id / resume_id / job_matching_id / user_id
-- 保持一致（这些列都是 32 字符雪花 id）。nullable 因为原始版与第一级
-- MATCH_GENERATED 版都不属于派生关系。
-- ----------------------------------------------------------------------------
SET @col_exists := (
  SELECT COUNT(*)
  FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'resume_versions'
    AND COLUMN_NAME = 'parent_version_id'
);

SET @ddl := IF(@col_exists = 0,
  'ALTER TABLE resume_versions ADD COLUMN parent_version_id VARCHAR(32) NULL AFTER job_matching_id',
  'SELECT ''parent_version_id column already exists, skipping''');

PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;


-- ----------------------------------------------------------------------------
-- Step 2: 加 ix_resume_versions_parent_version 索引（仅在不存在时）
-- ----------------------------------------------------------------------------
-- Phase 1 前端只需要按 parent_version_id 关系渲染枝状连线，单值查询
-- 不需要这个索引，但 Phase 2 会按 parent_version_id 反查子版本列表
-- （"该版本派生出了哪些新版本"），索引能避免全表扫描。
-- ----------------------------------------------------------------------------
SET @idx_exists := (
  SELECT COUNT(*)
  FROM INFORMATION_SCHEMA.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'resume_versions'
    AND INDEX_NAME = 'ix_resume_versions_parent_version'
);

SET @ddl := IF(@idx_exists = 0,
  'CREATE INDEX ix_resume_versions_parent_version ON resume_versions (parent_version_id)',
  'SELECT ''ix_resume_versions_parent_version index already exists, skipping''');

PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;


-- ----------------------------------------------------------------------------
-- Step 3: 可选 —— 加指向自身的外键 fk_resume_versions_parent
-- ----------------------------------------------------------------------------
-- 作用：源版本被物理清除时，由数据库自动把派生版本的 parent_version_id
-- 置 NULL（与模型层 ondelete=SET NULL 对齐）。SQLAlchemy ORM 不会主动
-- 创建这条 FK（项目里有"两表 collation 不一致 → ADD CONSTRAINT 失败"
-- 的历史教训），所以应用层目前只靠模型声明，数据库层是裸列。
--
-- 执行失败请忽略（collation 不一致时 ADD CONSTRAINT 会整体回滚），
-- 不影响功能：模型层 ondelete=SET NULL 仍由应用层 DELETE 路径触发。
-- ----------------------------------------------------------------------------
SET @fk_exists := (
  SELECT COUNT(*)
  FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'resume_versions'
    AND CONSTRAINT_NAME = 'fk_resume_versions_parent'
);

SET @ddl := IF(@fk_exists = 0,
  'ALTER TABLE resume_versions ADD CONSTRAINT fk_resume_versions_parent FOREIGN KEY (parent_version_id) REFERENCES resume_versions (id) ON DELETE SET NULL',
  'SELECT ''fk_resume_versions_parent already exists, skipping''');

-- 单独块执行，外键可能因 collation 不一致失败，失败不影响主流程
-- （应用层会兜底把 parent_version_id 置 NULL）。
-- 如需跳过外键，直接注释掉下面 3 行即可。
PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;


-- ============================================================================
-- 验证脚本（可选，跑完上面后跑一下确认）
-- ============================================================================
-- DESC resume_versions;
-- SHOW INDEX FROM resume_versions WHERE Key_name = 'ix_resume_versions_parent_version';
-- SELECT
--   CONSTRAINT_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
-- FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
-- WHERE TABLE_SCHEMA = DATABASE()
--   AND TABLE_NAME = 'resume_versions'
--   AND CONSTRAINT_NAME = 'fk_resume_versions_parent';
-- ============================================================================