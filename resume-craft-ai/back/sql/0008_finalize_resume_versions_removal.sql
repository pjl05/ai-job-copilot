-- ============================================================================
-- Migration 0008: 最终移除 resume_versions
--
-- 前置条件：先执行 0004_match_generated_to_resumes.sql，并部署已完全改读
-- resumes/documents 的应用代码。本脚本会在历史匹配简历或 Document 尚未迁移时
-- 主动中止，避免静默丢数据。
-- ============================================================================

SET NAMES utf8mb4;

DROP PROCEDURE IF EXISTS finalize_resume_versions_removal;
DELIMITER $$

CREATE PROCEDURE finalize_resume_versions_removal()
main: BEGIN
  DECLARE table_exists INT DEFAULT 0;
  DECLARE missing_resumes INT DEFAULT 0;
  DECLARE missing_documents INT DEFAULT 0;
  DECLARE invalid_references INT DEFAULT 0;
  DECLARE done INT DEFAULT 0;
  DECLARE fk_table VARCHAR(64);
  DECLARE fk_name VARCHAR(64);

  DECLARE CONTINUE HANDLER FOR NOT FOUND SET done = 1;

  SELECT COUNT(*) INTO table_exists
  FROM INFORMATION_SCHEMA.TABLES
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'resume_versions';

  IF table_exists = 0 THEN
    SELECT 'resume_versions already removed, skipping' AS migration_result;
    LEAVE main;
  END IF;

  SELECT COUNT(*) INTO missing_resumes
  FROM resume_versions rv
  WHERE rv.source_type = 'MATCH_GENERATED'
    AND NOT EXISTS (
      SELECT 1 FROM resumes r
      WHERE CONVERT(r.id USING utf8mb4) = CONVERT(rv.id USING utf8mb4)
        AND r.source_kind = 'match_generated'
    );

  IF missing_resumes > 0 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Cannot drop resume_versions: run migration 0004; generated resumes are missing';
  END IF;

  SELECT COUNT(*) INTO missing_documents
  FROM resume_versions rv
  WHERE rv.source_type = 'MATCH_GENERATED'
    AND NOT EXISTS (
      SELECT 1 FROM documents d
      WHERE CONVERT(d.resume_id USING utf8mb4) = CONVERT(rv.id USING utf8mb4)
    );

  IF missing_documents > 0 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Cannot drop resume_versions: generated resume documents are missing';
  END IF;

  -- 修复过渡代码曾把匹配输入从 A 错误改写成输出 B 的记录。B 仍通过
  -- source_matching_id 关联该匹配，jm.resume_id 必须恢复为 B 的来源简历 A。
  UPDATE job_matchings jm
  JOIN resumes output_resume
    ON CONVERT(output_resume.id USING utf8mb4) = CONVERT(jm.resume_id USING utf8mb4)
   AND CONVERT(output_resume.source_matching_id USING utf8mb4) = CONVERT(jm.id USING utf8mb4)
   AND CONVERT(output_resume.user_id USING utf8mb4) = CONVERT(jm.user_id USING utf8mb4)
  SET jm.resume_id = output_resume.source_upload_resume_id
  WHERE output_resume.source_kind = 'match_generated'
    AND output_resume.source_upload_resume_id IS NOT NULL;

  -- 历史兼容字段仍保留列名，但其值统一改为独立 Resume.id。MATCH_GENERATED
  -- 使用已迁移的同 id Resume；ORIGINAL 则归一化为它所指向的源 Resume。
  UPDATE job_matchings jm
  JOIN resume_versions rv
    ON CONVERT(rv.id USING utf8mb4) = CONVERT(jm.resume_version_id USING utf8mb4)
  JOIN resumes r
    ON CONVERT(r.id USING utf8mb4) = CONVERT(
      CASE WHEN rv.source_type = 'MATCH_GENERATED' THEN rv.id ELSE rv.resume_id END
      USING utf8mb4
    )
   AND CONVERT(r.user_id USING utf8mb4) = CONVERT(jm.user_id USING utf8mb4)
  SET jm.resume_id = r.id,
      jm.resume_version_id = CASE
        WHEN rv.source_type = 'MATCH_GENERATED' THEN r.id ELSE NULL END
  WHERE jm.resume_version_id IS NOT NULL;

  UPDATE chats c
  JOIN resume_versions rv
    ON CONVERT(rv.id USING utf8mb4) = CONVERT(c.resume_version_id USING utf8mb4)
  JOIN resumes r
    ON CONVERT(r.id USING utf8mb4) = CONVERT(
      CASE WHEN rv.source_type = 'MATCH_GENERATED' THEN rv.id ELSE rv.resume_id END
      USING utf8mb4
    )
   AND CONVERT(r.user_id USING utf8mb4) = CONVERT(c.user_id USING utf8mb4)
  SET c.resume_id = r.id,
      c.resume_version_id = CASE
        WHEN rv.source_type = 'MATCH_GENERATED' THEN r.id ELSE NULL END
  WHERE c.resume_version_id IS NOT NULL;

  UPDATE application_packs ap
  JOIN resume_versions rv
    ON CONVERT(rv.id USING utf8mb4) = CONVERT(ap.resume_version_id USING utf8mb4)
  JOIN resumes r
    ON CONVERT(r.id USING utf8mb4) = CONVERT(
      CASE WHEN rv.source_type = 'MATCH_GENERATED' THEN rv.id ELSE rv.resume_id END
      USING utf8mb4
    )
   AND CONVERT(r.user_id USING utf8mb4) = CONVERT(ap.user_id USING utf8mb4)
  SET ap.resume_id = r.id,
      ap.resume_version_id = CASE
        WHEN rv.source_type = 'MATCH_GENERATED' THEN r.id ELSE NULL END
  WHERE ap.resume_version_id IS NOT NULL;

  UPDATE job_matching_chat_messages msg
  JOIN resume_versions rv
    ON CONVERT(rv.id USING utf8mb4) = CONVERT(msg.resume_version_id USING utf8mb4)
  JOIN resumes r
    ON CONVERT(r.id USING utf8mb4) = CONVERT(
      CASE WHEN rv.source_type = 'MATCH_GENERATED' THEN rv.id ELSE rv.resume_id END
      USING utf8mb4
    )
  SET msg.resume_version_id = CASE
    WHEN rv.source_type = 'MATCH_GENERATED' THEN r.id ELSE NULL END
  WHERE msg.resume_version_id IS NOT NULL;

  SELECT
    (SELECT COUNT(*) FROM job_matchings jm
      WHERE jm.resume_version_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM resumes r WHERE CONVERT(r.id USING utf8mb4) = CONVERT(jm.resume_version_id USING utf8mb4)))
    + (SELECT COUNT(*) FROM chats c
      WHERE c.resume_version_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM resumes r WHERE CONVERT(r.id USING utf8mb4) = CONVERT(c.resume_version_id USING utf8mb4)))
    + (SELECT COUNT(*) FROM application_packs ap
      WHERE ap.resume_version_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM resumes r WHERE CONVERT(r.id USING utf8mb4) = CONVERT(ap.resume_version_id USING utf8mb4)))
    + (SELECT COUNT(*) FROM job_matching_chat_messages msg
      WHERE msg.resume_version_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM resumes r WHERE CONVERT(r.id USING utf8mb4) = CONVERT(msg.resume_version_id USING utf8mb4)))
  INTO invalid_references;

  IF invalid_references > 0 THEN
    SIGNAL SQLSTATE '45000'
      SET MESSAGE_TEXT = 'Cannot drop resume_versions: compatibility references are unresolved';
  END IF;

  -- 删除所有指向旧表的真实外键；约束名由数据库实际元数据决定。
  drop_fk_loop: LOOP
    SET done = 0;
    SET fk_table = NULL;
    SET fk_name = NULL;
    SELECT TABLE_NAME, CONSTRAINT_NAME INTO fk_table, fk_name
    FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
    WHERE TABLE_SCHEMA = DATABASE()
      AND REFERENCED_TABLE_NAME = 'resume_versions'
    LIMIT 1;
    IF done = 1 THEN
      LEAVE drop_fk_loop;
    END IF;
    SET @drop_fk_sql = CONCAT(
      'ALTER TABLE `', REPLACE(fk_table, '`', '``'),
      '` DROP FOREIGN KEY `', REPLACE(fk_name, '`', '``'), '`'
    );
    PREPARE drop_fk_stmt FROM @drop_fk_sql;
    EXECUTE drop_fk_stmt;
    DEALLOCATE PREPARE drop_fk_stmt;
  END LOOP;

  DROP TABLE resume_versions;
  SELECT 'resume_versions removed successfully' AS migration_result;
END$$

DELIMITER ;
CALL finalize_resume_versions_removal();
DROP PROCEDURE finalize_resume_versions_removal;
