-- ============================================================================
-- 0005: 补齐 job_matchings.resume_version_id 列
-- ============================================================================
-- 背景：JobMatching ORM 模型早已声明 resume_version_id（匹配历史按版本过滤、
-- 统一简历模型 apply 双写都依赖它），但该列从未进入任何建库 SQL / 增量迁移。
-- 现象：GET /api/v1/job-matchings?resume_id=... 报 1054
--       Unknown column 'job_matchings.resume_version_id' in 'field list'
-- （原版简历进入匹配区加载匹配历史时必现；版本简历因隔离逻辑跳过加载，
--   所以此前未暴露。）
--
-- 幂等：INFORMATION_SCHEMA 探测列不存在才执行 ALTER，可重复运行。
-- 2026-09-13  已在开发库手动执行过；本文件用于其他环境补齐。
-- ============================================================================

SET @col_exists = (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'job_matchings'
    AND COLUMN_NAME = 'resume_version_id'
);

SET @ddl = IF(
  @col_exists = 0,
  'ALTER TABLE job_matchings ADD COLUMN resume_version_id VARCHAR(32) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci NULL DEFAULT NULL AFTER resume_id, ADD INDEX ix_job_matchings_resume_version_id (resume_version_id ASC) USING BTREE',
  'SELECT ''job_matchings.resume_version_id already exists'' AS note'
);

PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- 校验（应返回 1 行）
SELECT COLUMN_NAME, COLUMN_TYPE
FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = DATABASE()
  AND TABLE_NAME = 'job_matchings'
  AND COLUMN_NAME = 'resume_version_id';
