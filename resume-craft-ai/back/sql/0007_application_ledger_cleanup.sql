-- ============================================================================
-- Migration 0007: 独立投递记录册清理旧录音字段
-- MySQL 8.x；幂等执行。执行前请先备份 review_notes 表。
--
-- 说明：
--   1. 新记录不再依赖 application_packs，因此无需新增数据库列。
--   2. 投递时间继续使用 application_records.created_at。
--   3. 以下 DROP COLUMN 会永久删除旧录音、转写和 AI 分析数据。
-- ============================================================================

SET NAMES utf8mb4;

SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'review_notes'
    AND COLUMN_NAME = 'audio_key'
);
SET @ddl := IF(@col_exists > 0,
  'ALTER TABLE review_notes DROP COLUMN audio_key',
  "SELECT 'review_notes.audio_key does not exist, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'review_notes'
    AND COLUMN_NAME = 'audio_transcript'
);
SET @ddl := IF(@col_exists > 0,
  'ALTER TABLE review_notes DROP COLUMN audio_transcript',
  "SELECT 'review_notes.audio_transcript does not exist, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'review_notes'
    AND COLUMN_NAME = 'audio_sentences'
);
SET @ddl := IF(@col_exists > 0,
  'ALTER TABLE review_notes DROP COLUMN audio_sentences',
  "SELECT 'review_notes.audio_sentences does not exist, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'review_notes'
    AND COLUMN_NAME = 'audio_analysis'
);
SET @ddl := IF(@col_exists > 0,
  'ALTER TABLE review_notes DROP COLUMN audio_analysis',
  "SELECT 'review_notes.audio_analysis does not exist, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'review_notes'
    AND COLUMN_NAME = 'audio_analyzed_at'
);
SET @ddl := IF(@col_exists > 0,
  'ALTER TABLE review_notes DROP COLUMN audio_analyzed_at',
  "SELECT 'review_notes.audio_analyzed_at does not exist, skipping'");
PREPARE stmt FROM @ddl; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 可选：把旧阶段名称迁移成新记录册使用的名称。
UPDATE application_records SET status = '待笔试' WHERE status = '笔试中';
UPDATE application_records SET status = '待面试' WHERE status = '面试中';

SELECT 'application ledger cleanup completed' AS result;
