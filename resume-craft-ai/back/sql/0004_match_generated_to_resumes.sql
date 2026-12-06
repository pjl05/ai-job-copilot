-- ============================================================================
-- Migration 0004: 匹配生成简历改写为独立 Resume —— 彻底去版本表
-- ----------------------------------------------------------------------------
-- 目标：
--   把 resume_versions 表里所有 MATCH_GENERATED 版本数据迁移到 resumes /
--   documents 表，作为用户独立简历管理。每份简历自包含 regions + preview，
--   统一走用户上传简历的分析/匹配流程。
--
-- 关键字段：
--   resumes.source_kind              ENUM('upload','pdf_upload','guided','match_generated')
--   resumes.source_matching_id       VARCHAR(32) NULL（关联 job_matchings.id）
--   resumes.source_upload_resume_id  VARCHAR(32) NULL（关联源上传简历，仅生成版用）
--   resumes.file_key/url             指向版本 docx（OSS documents/versions/{vid}/resume.docx）
--   documents（按 resume_id 唯一）   复用 documents 表，每份简历一份预览
--
-- 步骤：
--   1. 加 resumes.source_kind/source_matching_id/source_upload_resume_id 字段
--   2. 对每条 MATCH_GENERATED version 同步创建一份 Resume + Document 行
--   3. 把 regions_json 从 resume_versions 拷贝到 documents
--   4. 拷贝 OSS docx key 到 resumes.file_key/url
--   5. 验证完成后，DROP resume_versions 表（外键约束 + 索引）
--
-- 兼容性：
--   - IDEMPOTENT：列存在 / 行已迁则跳过
--   - 不锁大表：所有 DDL 为 INSTANT/INPLACE
--
-- 注意：
--   - 此迁移只在生产环境在协调窗口内执行（避免应用运行期间读到不一致状态）
--   - 停止应用后先用此 SQL 把历史数据搬完，再执行 0008 删除旧表，最后启动
--     已改为直接写 resumes/documents 的新应用代码。
-- ============================================================================

SET NAMES utf8mb4;

-- ----------------------------------------------------------------------------
-- Step 1: 加 resumes.source_kind + source_matching_id + source_upload_resume_id
-- ----------------------------------------------------------------------------
SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'resumes'
    AND COLUMN_NAME = 'source_kind'
);
SET @ddl := IF(@col_exists = 0,
  "ALTER TABLE resumes ADD COLUMN source_kind VARCHAR(20) NOT NULL DEFAULT 'upload' AFTER source",
  "SELECT 'resumes.source_kind already exists, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'resumes'
    AND COLUMN_NAME = 'source_matching_id'
);
SET @ddl := IF(@col_exists = 0,
  'ALTER TABLE resumes ADD COLUMN source_matching_id VARCHAR(32) NULL AFTER source_kind',
  "SELECT 'resumes.source_matching_id already exists, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'resumes'
    AND COLUMN_NAME = 'source_upload_resume_id'
);
SET @ddl := IF(@col_exists = 0,
  'ALTER TABLE resumes ADD COLUMN source_upload_resume_id VARCHAR(32) NULL AFTER source_matching_id',
  "SELECT 'resumes.source_upload_resume_id already exists, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 索引：按 source_kind 过滤（匹配库 Tab 用）+ 按 source_matching_id 反查
SET @idx_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'resumes'
    AND INDEX_NAME = 'ix_resumes_source_kind'
);
SET @ddl := IF(@idx_exists = 0,
  'CREATE INDEX ix_resumes_source_kind ON resumes (user_id, source_kind)',
  "SELECT 'ix_resumes_source_kind already exists, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @idx_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.STATISTICS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'resumes'
    AND INDEX_NAME = 'ix_resumes_source_matching'
);
SET @ddl := IF(@idx_exists = 0,
  'CREATE INDEX ix_resumes_source_matching ON resumes (source_matching_id)',
  "SELECT 'ix_resumes_source_matching already exists, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;


-- ----------------------------------------------------------------------------
-- Step 2: 把每条 MATCH_GENERATED version 迁移到 resumes + documents
-- ----------------------------------------------------------------------------
-- 字段对应：
--   resume_versions.id           -> resumes.id (沿用 version id 避免破坏外键)
--   resume_versions.user_id      -> resumes.user_id
--   resume_versions.resume_id    -> resumes.source_upload_resume_id（源上传简历）
--   resume_versions.job_matching_id -> resumes.source_matching_id
--   resume_versions.version_name -> resumes.file_key 用作命名（可放入 raw_text 或新字段，
--                                   这里塞到 parsed_json 顶层 key 'version_name'）
--   resume_versions.file_key     -> resumes.file_key（已是 documents/versions/{vid}/resume.docx）
--   resume_versions.file_url     -> resumes.file_url
--   resume_versions.parsed_json  -> resumes.parsed_json（保留）
--   resume_versions.regions_json -> documents.regions_json
--   resume_versions.preview_urls (在 parsed_json 内) -> documents.preview_keys
--   resume_versions.paragraphs/text_blocks (parsed_json 内) -> documents 对应字段
--   resume_versions.created_at   -> resumes.created_at
--   resume_versions.updated_at   -> resumes.updated_at
--   resume_versions.source_type  -> resumes.source_kind='match_generated'
--
-- documents 表行：每份简历 1 份（unique on resume_id），status='READY'，
--   preview_keys=[每页 OSS key]，paragraphs_json/text_blocks_json/regions_json 拷贝。
--   page_count/page_width/page_height 也从 parsed_json 取。
-- ----------------------------------------------------------------------------

INSERT INTO resumes (
  id, user_id, file_key, file_url, file_type, file_size, page_count,
  source, source_kind, source_matching_id, source_upload_resume_id,
  status, raw_text, parsed_json,
  processed_at, created_at, updated_at, deleted_at,
  converted_key, converted_url, photo_key, photo_url
)
SELECT
  rv.id,
  rv.user_id,
  rv.file_key,
  rv.file_url,
  'docx'  AS file_type,   -- 线上 job_matchings 无 resume_file_type/resume_file_size 列
  0       AS file_size,
  COALESCE(JSON_EXTRACT(rv.parsed_json, '$.page_count'), 1) AS page_count,
  'upload'                                       AS source,
  'match_generated'                              AS source_kind,
  rv.job_matching_id                             AS source_matching_id,
  rv.resume_id                                   AS source_upload_resume_id,
  'PARSED'                                       AS status,
  NULL                                           AS raw_text,
  JSON_SET(
    COALESCE(rv.parsed_json, JSON_OBJECT()),
    '$.version_name', rv.version_name
  )                                              AS parsed_json,
  NOW()                                          AS processed_at,
  rv.created_at,
  rv.updated_at,
  NULL                                           AS deleted_at,
  NULL, NULL, NULL, NULL
FROM resume_versions rv
-- CONVERT：resumes/job_matchings/resume_versions 三表 collation 不一致
-- （unicode_ci vs 0900_ai_ci），直接比较会报 1267 Illegal mix of collations
LEFT JOIN job_matchings jm
       ON CONVERT(jm.id USING utf8mb4) = CONVERT(rv.job_matching_id USING utf8mb4)
WHERE rv.source_type = 'MATCH_GENERATED'
  AND NOT EXISTS (
    SELECT 1 FROM resumes r
    WHERE CONVERT(r.id USING utf8mb4) = CONVERT(rv.id USING utf8mb4)
  );


-- ----------------------------------------------------------------------------
-- Step 3: documents 行（每份简历一份预览）
-- ----------------------------------------------------------------------------
-- 注意：原 resume_versions 有 ORIGINAL 行（与源上传简历共用同一 file_key，
--   我们不强迁——它本来在 source_resume.docx 里，documents 里已有源简历的预览）。
--   仅 MATCH_GENERATED 需要新建 documents 行。
-- ----------------------------------------------------------------------------

INSERT INTO documents (
  id, user_id, resume_id,
  original_key, modified_key,
  preview_keys, metadata_key,
  status,
  page_count, page_width, page_height,
  paragraphs_json, text_blocks_json,
  regions_json,
  error_message,
  created_at, updated_at
)
SELECT
  CONCAT('d_g', SUBSTRING(rv.id, 3)) AS id,  -- 避免和源 resume 的 d_xxx 冲突
  rv.user_id,
  rv.id                          AS resume_id,
  rv.file_key,
  NULL                           AS modified_key,
  -- preview_keys 必须存 OSS key（读取时 to_response_data 拼 public_url）。
  -- 旧版本 parsed_json 只缓存了完整 URL（preview_urls），新版本（2026-09-13 起）
  -- 生成时同时缓存 preview_keys。两者取其一，URL 需去掉公网前缀转回 key。
  COALESCE(
    JSON_EXTRACT(rv.parsed_json, '$.preview_keys'),
    CASE
      WHEN JSON_EXTRACT(rv.parsed_json, '$.preview_urls') IS NOT NULL THEN
        -- 如需迁移历史数据，请将下方占位域名替换为实际的 OSS 公网访问前缀
        CAST(REPLACE(CAST(JSON_EXTRACT(rv.parsed_json, '$.preview_urls') AS CHAR),
                     'https://your-oss-bucket.oss-cn-hangzhou.aliyuncs.com/', '') AS JSON)
      ELSE JSON_ARRAY()
    END
  )                              AS preview_keys,
  NULL                           AS metadata_key,
  'READY'                        AS status,
  COALESCE(JSON_EXTRACT(rv.parsed_json, '$.page_count'), 1) AS page_count,
  COALESCE(JSON_EXTRACT(rv.parsed_json, '$.page_width'),  0) AS page_width,
  COALESCE(JSON_EXTRACT(rv.parsed_json, '$.page_height'), 0) AS page_height,
  JSON_OBJECT('items', COALESCE(JSON_EXTRACT(rv.parsed_json, '$.paragraphs'),
                                 JSON_ARRAY())) AS paragraphs_json,
  JSON_OBJECT('items', COALESCE(JSON_EXTRACT(rv.parsed_json, '$.text_blocks'),
                                 JSON_ARRAY())) AS text_blocks_json,
  rv.regions_json,
  NULL                           AS error_message,
  rv.created_at,
  rv.updated_at
FROM resume_versions rv
WHERE rv.source_type = 'MATCH_GENERATED'
  AND NOT EXISTS (
    SELECT 1 FROM documents d
    WHERE CONVERT(d.resume_id USING utf8mb4) = CONVERT(rv.id USING utf8mb4)
  );


-- ============================================================================
-- Step 4: 验证数据完整性后执行 0008_finalize_resume_versions_removal.sql
-- ============================================================================
-- 验证：
--   SELECT COUNT(*) FROM resumes WHERE source_kind='match_generated';
--     应当等于迁移前 SELECT COUNT(*) FROM resume_versions WHERE source_type='MATCH_GENERATED';
--   SELECT COUNT(*) FROM documents WHERE resume_id IN (SELECT id FROM resumes WHERE source_kind='match_generated');
--     应当等于 MATCH_GENERATED 数量。
--
-- 0008 会重复校验数量、归一化历史引用、动态移除外键并 DROP 旧表。
-- ============================================================================
