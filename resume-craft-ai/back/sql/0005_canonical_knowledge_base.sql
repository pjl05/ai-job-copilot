-- Canonical personal knowledge base.
-- Safe to run repeatedly on MySQL 8+.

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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
