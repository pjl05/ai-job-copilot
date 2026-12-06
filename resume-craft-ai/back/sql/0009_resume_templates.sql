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
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

ALTER TABLE resumes ADD COLUMN template_id VARCHAR(32) NULL;
ALTER TABLE resumes ADD COLUMN template_version INT NULL;
ALTER TABLE resumes ADD COLUMN template_snapshot_json JSON NULL;
CREATE INDEX ix_resumes_template_id ON resumes (template_id);
