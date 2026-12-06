-- ============================================================================
-- Migration 0002: guided_sessions.state_json — 方向梳理 schema v2
-- ----------------------------------------------------------------------------
-- 目标：把 state_json 升级到 schema_version=2，主要变化：
--   1. state_json.schema_version = 2
--   2. state_json.directions.selected 由 [str] 升级为 [{name, source}]
--      （source 取值："wish" | "ai_pick"；老数据默认 "ai_pick"）
--   3. state_json.directions 新增字段：
--        wishes               JSON 数组，用户意愿（标签 + 自填）
--        wish_courses_text    字符串，用户在「不知道」分支额外填的课程
--        wish_empty_explained 布尔，是否走「不知道」分支
--
-- 兼容性：本迁移 IDEMPOTENT；再次执行不会修改已升级过的数据。
--
-- 执行方式：
--   1. 生产环境可手动执行本文件（用 mysql 客户端 / Navicat）；
--   2. 也可由 app 启动时调用 startup_migrations.py 中的
--      _run_guided_v2_migration（按 `;` 切分逐条 execute）。
--
-- 注意：本文件按"原子语句"组织，避免 DELIMITER / 存储过程依赖，便于
-- SQLAlchemy text() 直接逐句执行；与生产手工执行的语义等价。
-- ============================================================================

SET NAMES utf8mb4;


-- ----------------------------------------------------------------------------
-- Step 1: 给所有会话写入 schema_version=2（仅在缺失或非 2 时）
-- ----------------------------------------------------------------------------
UPDATE guided_sessions
SET state_json = JSON_SET(state_json, '$.schema_version', 2)
WHERE state_json IS NOT NULL
  AND (
    JSON_EXTRACT(state_json, '$.schema_version') IS NULL
    OR JSON_EXTRACT(state_json, '$.schema_version') <> 2
  );


-- ----------------------------------------------------------------------------
-- Step 2: selected 兜底为数组（极端脏数据 → 空数组）
-- ----------------------------------------------------------------------------
UPDATE guided_sessions
SET state_json = JSON_SET(state_json, '$.directions.selected', JSON_ARRAY())
WHERE state_json IS NOT NULL
  AND JSON_TYPE(JSON_EXTRACT(state_json, '$.directions.selected')) <> 'ARRAY';


-- ----------------------------------------------------------------------------
-- Step 3: 把 selected 里的字符串元素升级为 {name, source:'ai_pick'}
-- 用 JSON_TABLE 取出每条会话的 selected 元素，识别字符串，逐会话重建。
--
-- 做法：对每个会话，用 JSON_ARRAYAGG 把所有 STRING 元素转成对象，把所有
-- OBJECT 元素（无论是否已是 v2）原样保留（剔除 null 元素），最后 JSON_SET 回去。
--
-- 注：MySQL 8.0.19+ 支持 JSON_ARRAYAGG 中的 ORDER BY；为保持版本兼容，本
-- 脚本不依赖稳定顺序，只保证"全量重建 + 去 null"。
-- ----------------------------------------------------------------------------

-- 3.1 把"含有字符串元素"的会话 id 收集到临时表。
DROP TEMPORARY TABLE IF EXISTS _tmp_v2_has_str;
CREATE TEMPORARY TABLE _tmp_v2_has_str (id VARCHAR(32) PRIMARY KEY);

INSERT INTO _tmp_v2_has_str (id)
SELECT DISTINCT gs.id
FROM guided_sessions gs,
     JSON_TABLE(
         JSON_EXTRACT(gs.state_json, '$.directions.selected'),
         '$[*]' COLUMNS (sel_val JSON PATH '$')
     ) AS jt
WHERE gs.state_json IS NOT NULL
  AND JSON_EXTRACT(gs.state_json, '$.schema_version') = 2
  AND JSON_TYPE(JSON_EXTRACT(gs.state_json, '$.directions.selected')) = 'ARRAY'
  AND JSON_TYPE(jt.sel_val) = 'STRING';


-- 3.2 逐会话重建 selected。
-- 使用一条 UPDATE + 关联子查询（subquery with JSON_TABLE）批量处理：
-- 对每个待处理的 id，把 selected 整体替换为重建后的数组。
UPDATE guided_sessions gs
JOIN _tmp_v2_has_str t ON gs.id = t.id
SET gs.state_json = JSON_SET(
    gs.state_json,
    '$.directions.selected',
    (
        SELECT COALESCE(JSON_ARRAYAGG(
            CASE
                WHEN JSON_TYPE(jt.sel_val) = 'STRING'
                    THEN JSON_OBJECT('name', JSON_UNQUOTE(jt.sel_val), 'source', 'ai_pick')
                WHEN JSON_TYPE(jt.sel_val) = 'OBJECT'
                    AND JSON_EXTRACT(jt.sel_val, '$.name') IS NOT NULL
                    THEN JSON_OBJECT(
                        'name',  JSON_UNQUOTE(JSON_EXTRACT(jt.sel_val, '$.name')),
                        'source', COALESCE(JSON_UNQUOTE(JSON_EXTRACT(jt.sel_val, '$.source')), 'ai_pick')
                    )
                ELSE JSON_OBJECT('__skip__', '__skip__')   -- 占位，下面过滤
            END
        ), JSON_ARRAY())
        FROM JSON_TABLE(
            JSON_EXTRACT(gs.state_json, '$.directions.selected'),
            '$[*]' COLUMNS (sel_val JSON PATH '$')
        ) AS jt
        WHERE
            (JSON_TYPE(jt.sel_val) = 'STRING')
            OR (JSON_TYPE(jt.sel_val) = 'OBJECT' AND JSON_EXTRACT(jt.sel_val, '$.name') IS NOT NULL)
    )
)
WHERE JSON_EXTRACT(gs.state_json, '$.schema_version') = 2;


-- 3.3 清理临时表。
DROP TEMPORARY TABLE IF EXISTS _tmp_v2_has_str;


-- ----------------------------------------------------------------------------
-- Step 4: 兜底补字段 wishes / wish_courses_text / wish_empty_explained
-- ----------------------------------------------------------------------------

-- 4.1 wishes：缺失或非数组时补 []。
UPDATE guided_sessions
SET state_json = JSON_SET(state_json, '$.directions.wishes', JSON_ARRAY())
WHERE state_json IS NOT NULL
  AND JSON_EXTRACT(state_json, '$.schema_version') = 2
  AND (
    JSON_TYPE(JSON_EXTRACT(state_json, '$.directions.wishes')) IS NULL
    OR JSON_TYPE(JSON_EXTRACT(state_json, '$.directions.wishes')) <> 'ARRAY'
  );


-- 4.2 wish_courses_text：缺失时补 ""。
UPDATE guided_sessions
SET state_json = JSON_SET(state_json, '$.directions.wish_courses_text', JSON_QUOTE(''))
WHERE state_json IS NOT NULL
  AND JSON_EXTRACT(state_json, '$.schema_version') = 2
  AND JSON_TYPE(JSON_EXTRACT(state_json, '$.directions.wish_courses_text')) IS NULL;


-- 4.3 wish_empty_explained：缺失时根据 wishes + wish_courses_text 推断。
UPDATE guided_sessions
SET state_json = JSON_SET(
    state_json,
    '$.directions.wish_empty_explained',
    CASE
        WHEN JSON_LENGTH(JSON_EXTRACT(state_json, '$.directions.wishes')) > 0
            THEN CAST(0 AS JSON)
        WHEN JSON_UNQUOTE(JSON_EXTRACT(state_json, '$.directions.wish_courses_text')) <> ''
            THEN CAST(0 AS JSON)
        ELSE CAST(1 AS JSON)
    END
)
WHERE state_json IS NOT NULL
  AND JSON_EXTRACT(state_json, '$.schema_version') = 2
  AND JSON_TYPE(JSON_EXTRACT(state_json, '$.directions.wish_empty_explained')) IS NULL;


-- ----------------------------------------------------------------------------
-- Step 5: 验证（开发期可手动跑，线上可注释）
-- ----------------------------------------------------------------------------
-- SELECT
--     JSON_EXTRACT(state_json, '$.schema_version') AS sv,
--     JSON_TYPE(JSON_EXTRACT(state_json, '$.directions.selected')) AS sel_type,
--     COUNT(*) AS cnt
-- FROM guided_sessions
-- GROUP BY sv, sel_type;
--
-- 抽样验证某条 selected 已被升级：
-- SELECT
--     JSON_PRETTY(JSON_EXTRACT(state_json, '$.directions'))
-- FROM guided_sessions LIMIT 5;