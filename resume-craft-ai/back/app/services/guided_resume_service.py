"""引导式「从0生成简历」service.

会话持久化在 guided_sessions 表（每用户至多 1 行）：
- current_node 跟踪步骤（STEP1_PROFILE…STEP8_DONE）。
- state_json 存各步进度（directions/experiences/soft/photo/preview/generated）。
- active_resume_id 在 Step8 生成后写入；非空即「已锁定」，所有写操作拒绝。

profile（基本/教育/奖项/社交）以 user_profile_sources 表为唯一事实源（Step1
编辑直接 PATCH /profile-source），本 service 在需要时从 DB 读取，不缓存在
session 里，避免双源不一致。
"""
from __future__ import annotations

import secrets
import string
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.core.logging import get_logger
from app.llm.chains import guided_steps as chain
from app.models import GuidedSession, Resume, ResumeStatus
from app.services.docx_service import count_pdf_pages, docx_to_pdf, render_version_preview
from app.services import user_profile_source_service as ups
from app.services import resume_template_service as template_svc
from app.services.resume_template_renderer import render_resume_template
from app.storage.oss import download_bytes, upload_bytes

log = get_logger("guided_resume_service")

_ALPHABET = string.ascii_lowercase + string.digits


def _new_id(prefix: str) -> str:
    return f"{prefix}_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


def _exp_id() -> str:
    return "exp_" + "".join(secrets.choice(_ALPHABET) for _ in range(10))


def _normalize_experience_ids(experiences: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """为 experiences 数组里空 id 或重复 id 的条目补一个稳定的 exp_xxx。

    背景：前端 Step3 手动新增段时历史上会先传 id=''，多段共享 '' 会导致
    Step4 用 starMap[id] 互相覆盖，前端展示成「两段同一份 STAR」。
    这里在写库前做兜底规整，保证库里存的每条都有唯一 id，从根上隔离。
    """
    if not experiences:
        return experiences or []
    seen: set[str] = set()
    for e in experiences:
        eid = e.get("id")
        if not isinstance(eid, str) or not eid or eid in seen:
            e["id"] = _exp_id()
        seen.add(e["id"])
    return experiences


# ============================================================
# 文本拼装 helpers（喂给 LLM）
# ============================================================


def _education_text(education: list[dict[str, Any]]) -> str:
    if not education:
        return "无"
    lines: list[str] = []
    for e in education:
        line = (
            f"{e.get('school', '')} · {e.get('degree', '')} · {e.get('major', '')}"
            f"（{e.get('start', '')}-{e.get('end', '')}）"
        )
        if e.get("gpa"):
            line += f" GPA:{e['gpa']}"
        if e.get("major_courses"):
            line += f" 主修课程:{e['major_courses']}"
        lines.append(line)
    return "\n".join(lines)


def _major_courses(education: list[dict[str, Any]]) -> str:
    parts = [e.get("major_courses", "") for e in education if e.get("major_courses")]
    return "；".join(parts) or "无"


def _edu_period(education: list[dict[str, Any]]) -> str:
    if not education:
        return "未提供"
    e = education[0]
    return f"{e.get('start', '')}-{e.get('end', '')}"


def _experiences_text(experiences: list[dict[str, Any]]) -> str:
    if not experiences:
        return "无"
    lines: list[str] = []
    for i, e in enumerate(experiences, 1):
        star = e.get("star") or {}
        head = f"{i}. [{e.get('type', '')}] {e.get('org', '')} | {e.get('role', '')} | {e.get('time', '')}"
        duty = f"   职责：{e.get('duty', '')}"
        res = f"   成果：{e.get('result', '')}"
        s, t, a, r = star.get("s", ""), star.get("t", ""), star.get("a", ""), star.get("r", "")
        star_txt = f"   STAR：S={s} T={t} A={a} R={r}" if (s or t or a or r) else ""
        lines.append("\n".join(x for x in [head, duty, res, star_txt] if x))
    return "\n".join(lines)


def _basic_text(basic: dict[str, Any]) -> str:
    parts = [
        f"姓名:{basic.get('name', '')}",
        f"性别:{basic.get('gender', '')}",
        f"电话:{basic.get('phone', '')}",
        f"邮箱:{basic.get('email', '')}",
        f"所在地:{basic.get('location', '')}",
    ]
    return " ".join(parts)


def _socials_text(socials: list[dict[str, Any]]) -> str:
    return (
        "；".join(f"{s.get('platform', '')}:{s.get('account', '')}" for s in socials)
        or "无"
    )


def _direction(state: dict[str, Any]) -> str:
    """把 selected 拼成给 LLM 的方向锚点字符串。

    兼容 v1 `selected: [str]` 与 v2 `selected: [{name, source}]`。
    """
    sel = (state.get("directions") or {}).get("selected") or []
    names: list[str] = []
    for s in sel:
        if isinstance(s, dict):
            n = s.get("name")
            if isinstance(n, str) and n:
                names.append(n)
        elif isinstance(s, str) and s:
            names.append(s)
    return " / ".join(names) if names else "未指定"


def _apply_preview_edits(
    career_intention: str,
    sections: list[dict[str, Any]],
    edits: dict[str, str] | None,
) -> tuple[str, list[dict[str, Any]]]:
    """Apply Step7 user wording after LLM assembly.

    Step7 is an explicit user edit, so its non-empty text wins over the LLM
    wording.  One-page compaction may still shorten it later when the user has
    explicitly chosen that mode.
    """
    if not isinstance(edits, dict):
        return career_intention, sections
    cleaned = {k: v.strip() for k, v in edits.items() if isinstance(v, str) and v.strip()}
    if "intention" in cleaned:
        career_intention = cleaned["intention"]
    category_map = {
        "education": "education", "experience": "experience",
        "project": "project", "skill": "skill", "award": "award",
        "summary": "summary",
    }
    result = [dict(section) for section in sections]
    for edit_key, category in category_map.items():
        if edit_key not in cleaned:
            continue
        hit = next((section for section in result if section.get("category") == category), None)
        if hit:
            hit["content"] = cleaned[edit_key]
        else:
            result.append({
                "category": category,
                "label": {
                    "education": "教育背景", "experience": "实习 / 工作经历",
                    "project": "项目经历", "skill": "个人技能",
                    "award": "荣誉奖项", "summary": "自我评价",
                }[category],
                "content": cleaned[edit_key],
            })
    return career_intention, result


# ============================================================
# state_json schema 迁移（v1 → v2）
# ============================================================
# v2 主要变化：selected 由 [str] 升级为 [{name, source}]，并新增
# wishes / wish_courses_text / wish_empty_explained 字段。
# 老数据原地升级，无需 SQL 改动（state_json 是 JSON 列）。

_DIRECTIONS_SCHEMA_VERSION = 2


def _migrate_state_v2(state: dict[str, Any]) -> dict[str, Any]:
    """原地把 state_json 升级到 v2 schema。无侵入：老字段全保留，仅补/转。

    幂等：再跑一次不会有副作用。
    """
    if not isinstance(state, dict):
        return {"schema_version": _DIRECTIONS_SCHEMA_VERSION}
    if state.get("schema_version") == _DIRECTIONS_SCHEMA_VERSION:
        # 已是 v2；做一次轻量兜底（防脏数据）
        d = state.get("directions")
        if isinstance(d, dict):
            sel = d.get("selected")
            if not isinstance(sel, list):
                d["selected"] = []
            else:
                d["selected"] = [
                    ({"name": s, "source": "ai_pick"} if isinstance(s, str) else s)
                    for s in sel
                    if isinstance(s, (str, dict))
                ]
        return state

    # v1 → v2
    new_state = dict(state)
    new_state["schema_version"] = _DIRECTIONS_SCHEMA_VERSION
    d = new_state.get("directions")
    if not isinstance(d, dict):
        d = {}
    new_d = dict(d)
    # 升级 selected
    raw_sel = new_d.get("selected") or []
    if isinstance(raw_sel, list):
        upgraded: list[dict[str, Any]] = []
        for s in raw_sel:
            if isinstance(s, str) and s:
                upgraded.append({"name": s, "source": "ai_pick"})
            elif isinstance(s, dict) and s.get("name"):
                upgraded.append(
                    {
                        "name": s["name"],
                        "source": s.get("source") or "ai_pick",
                    }
                )
        new_d["selected"] = upgraded
    else:
        new_d["selected"] = []
    # 兜底补字段
    new_d.setdefault("wishes", [])
    new_d.setdefault("wish_courses_text", "")
    new_d.setdefault(
        "wish_empty_explained",
        not (new_d.get("wishes") or []) and not (new_d.get("wish_courses_text") or ""),
    )
    new_state["directions"] = new_d
    return new_state


# ============================================================
# 会话 CRUD
# ============================================================


async def get_or_create_session(db: AsyncSession, *, user_id: str) -> GuidedSession:
    row = await db.scalar(
        select(GuidedSession).where(GuidedSession.user_id == user_id)
    )
    if row is None:
        row = GuidedSession(
            id=_new_id("gs"),
            user_id=user_id,
            current_node="STEP1_PROFILE",
            state_json={"schema_version": _DIRECTIONS_SCHEMA_VERSION},
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
        log.info("guided_session_created", user_id=user_id, session_id=row.id)
        return row

    # 老会话：把 state_json 升级到 v2（幂等）。
    upgraded = _migrate_state_v2(row.state_json or {})
    if upgraded is not row.state_json or upgraded.get("schema_version") != (
        row.state_json or {}
    ).get("schema_version"):
        row.state_json = upgraded
        await db.commit()
        await db.refresh(row)
        log.info("guided_state_upgraded", user_id=user_id, session_id=row.id)
    return row


def _ensure_unlocked(session: GuidedSession) -> None:
    if session.active_resume_id:
        raise ConflictError("简历已生成，无法再次操作；如需重做请点击「重新生成」")


async def reset_session(db: AsyncSession, *, user_id: str) -> GuidedSession:
    """重置引导会话：清空进度回到 STEP1，解除锁定（不删除已生成的简历）。

    用于「重新生成」：旧简历保留在简历库，用户重新走 8 步生成新简历。
    纯 DB 操作，不计 LLM 配额。
    2026-08-24: 体验模式用户只允许从 0 生成 1 次，禁止「重新生成」二次生成。
    """
    from app.core.trial_quota import raise_if_trial_exceeded
    from app.core.feature_quota import check_and_incr_feature_quota
    from app.core.exceptions import FeatureQuotaExceededError

    await raise_if_trial_exceeded(db, user_id=user_id, kind="guided_generate")
    # 2026-09-03：付费档每日 generate 2 次上限
    feature_result = await check_and_incr_feature_quota(
        db, user_id=user_id, kind="guided_generate"
    )
    if feature_result is not None:
        _, msg = feature_result
        raise FeatureQuotaExceededError(msg)

    row = await get_or_create_session(db, user_id=user_id)
    row.current_node = "STEP1_PROFILE"
    row.state_json = {"schema_version": _DIRECTIONS_SCHEMA_VERSION}
    row.active_resume_id = None
    await db.commit()
    await db.refresh(row)
    log.info("guided_session_reset", user_id=user_id, session_id=row.id)
    return row


async def patch_session(
    db: AsyncSession,
    *,
    user_id: str,
    current_node: str | None = None,
    state_patch: dict[str, Any] | None = None,
) -> GuidedSession:
    row = await get_or_create_session(db, user_id=user_id)
    _ensure_unlocked(row)
    changed = False
    if current_node:
        row.current_node = current_node
        changed = True
    if state_patch:
        st = dict(row.state_json or {})
        st.update(state_patch)
        # 兜底：前端送来的 experiences[] 中如有空/重复 id，自动补唯一 id，
        # 防止 Step4 按 id 取 STAR 时互相覆盖。
        if isinstance(st.get("experiences"), list):
            _normalize_experience_ids(st["experiences"])
        # v2 兜底：patch 进来的 directions.selected 也要归一化为对象数组
        if isinstance(st.get("directions"), dict):
            d = st["directions"]
            sel_raw = d.get("selected")
            if isinstance(sel_raw, list):
                norm = []
                for s in sel_raw:
                    if isinstance(s, str) and s:
                        norm.append({"name": s, "source": "ai_pick"})
                    elif isinstance(s, dict) and s.get("name"):
                        norm.append({
                            "name": s["name"],
                            "source": s.get("source") or "ai_pick",
                        })
                d["selected"] = norm
            d.setdefault("wishes", [])
            d.setdefault("wish_courses_text", "")
            d.setdefault("wish_empty_explained",
                         not d.get("wishes") and not d.get("wish_courses_text"))
        st["schema_version"] = _DIRECTIONS_SCHEMA_VERSION
        row.state_json = st
        changed = True
    if changed:
        await db.commit()
        await db.refresh(row)
    return row


def _set_state(session: GuidedSession, **kwargs: Any) -> None:
    """顶层浅合并 kwargs 进 state_json 并重新赋值（触发变更检测）。"""
    st = dict(session.state_json or {})
    st.update(kwargs)
    session.state_json = st


# ============================================================
# Step2 — 画像 & 方向
# ============================================================


async def suggest_directions(db: AsyncSession, *, user_id: str) -> dict[str, Any]:
    """老端点（兼容保留）：基于课程直接出方向。v2 用户应改用 match_directions。"""
    session = await get_or_create_session(db, user_id=user_id)
    _ensure_unlocked(session)
    profile = await ups.serialize_for_user(db, user_id=user_id)
    basic = profile.basic.model_dump()
    education = [e.model_dump() for e in profile.education]

    data = await chain.suggest_directions(
        name=basic.get("name", ""),
        gender=basic.get("gender", ""),
        education_text=_education_text(education),
        major_courses=_major_courses(education),
    )
    portrait = data.get("portrait", "")
    options = data.get("options") or []

    directions = dict((session.state_json or {}).get("directions") or {})
    directions["portrait"] = portrait
    directions["options"] = options
    # 老端点不读 wishes；兜底字段
    directions.setdefault("wishes", [])
    directions.setdefault("wish_courses_text", "")
    directions.setdefault("wish_empty_explained", True)
    _set_state(session, directions=directions)
    await db.commit()
    return {"portrait": portrait, "options": options}


async def match_directions(
    db: AsyncSession,
    *,
    user_id: str,
    wishes: list[str] | None = None,
    courses_text: str = "",
) -> dict[str, Any]:
    """Step2B：基于「用户意愿 + 课程」给出带 match_score 的方向推荐。

    - wishes：来自 Step2A 的用户意愿（标签 + 自填），可空。
    - courses_text：来自 Step2B(b) 用户额外填的课程；为空时回退到 profile 主修课。

    写回 state.directions = {portrait, options, wishes, wish_courses_text,
    wish_empty_explained}，保留已有 selected 不变。
    """
    session = await get_or_create_session(db, user_id=user_id)
    _ensure_unlocked(session)

    wishes_clean = [w.strip() for w in (wishes or []) if isinstance(w, str) and w.strip()]
    courses_text = (courses_text or "").strip()

    profile = await ups.serialize_for_user(db, user_id=user_id)
    education = [e.model_dump() for e in profile.education]

    # 课程回退：用户没填 → 用 profile 主修课
    major_courses = courses_text or _major_courses(education)
    wishes_empty = not wishes_clean and not courses_text

    data = await chain.match_directions(
        user_wishes="；".join(wishes_clean),
        wishes_empty=wishes_empty,
        education_text=_education_text(education),
        major_courses=major_courses,
    )
    portrait = data.get("portrait", "")
    options = data.get("options") or []

    directions = dict((session.state_json or {}).get("directions") or {})
    directions["portrait"] = portrait
    directions["options"] = options
    directions["wishes"] = wishes_clean
    directions["wish_courses_text"] = courses_text
    directions["wish_empty_explained"] = wishes_empty
    # selected 不动：用户后面在 Step2C 才勾选
    _set_state(session, directions=directions)
    await db.commit()
    return {
        "portrait": portrait,
        "options": options,
        "wishes": wishes_clean,
        "wish_courses_text": courses_text,
        "wish_empty_explained": wishes_empty,
    }


# ============================================================
# Step3 兜底① — 包装校园经历
# ============================================================


async def analyze_experience(
    db: AsyncSession, *, user_id: str, raw_text: str
) -> dict[str, Any]:
    session = await get_or_create_session(db, user_id=user_id)
    _ensure_unlocked(session)
    direction = _direction(session.state_json or {})

    data = await chain.analyze_experience(direction=direction, raw_text=raw_text)
    new_exps = data.get("experiences") or []

    exps = list((session.state_json or {}).get("experiences") or [])
    for e in new_exps:
        e["id"] = _exp_id()
        e.setdefault("type", "project")
        e.setdefault("star", None)
        exps.append(e)
    _set_state(session, experiences=exps)
    await db.commit()
    return {"experiences": exps}


# ============================================================
# Step3 兜底② — 生成经历
# ============================================================


async def generate_experience(db: AsyncSession, *, user_id: str) -> dict[str, Any]:
    session = await get_or_create_session(db, user_id=user_id)
    _ensure_unlocked(session)
    state = session.state_json or {}
    direction = _direction(state)
    profile = await ups.serialize_for_user(db, user_id=user_id)
    education = [e.model_dump() for e in profile.education]
    basic = profile.basic.model_dump()

    data = await chain.generate_experience(
        direction=direction,
        gender=basic.get("gender", ""),
        edu_period=_edu_period(education),
        major_courses=_major_courses(education),
    )
    new_exps = data.get("experiences") or []

    exps = list(state.get("experiences") or [])
    for e in new_exps:
        e["id"] = _exp_id()
        e.setdefault("type", "project")
        e.setdefault("star", None)
        exps.append(e)
    _set_state(session, experiences=exps)
    await db.commit()
    return {"experiences": exps}


# ============================================================
# Step4 — STAR 结构化（对未结构化的经历逐条 STAR 化）
# ============================================================


async def starize_experiences(db: AsyncSession, *, user_id: str) -> dict[str, Any]:
    session = await get_or_create_session(db, user_id=user_id)
    _ensure_unlocked(session)
    state = session.state_json or {}
    direction = _direction(state)
    exps = list(state.get("experiences") or [])

    for e in exps:
        if e.get("star"):
            continue
        try:
            star = await chain.starize_experience(direction=direction, experience=e)
            e["star"] = star
        except Exception:
            log.exception("guided_star_failed", exp_id=e.get("id"))
            e["star"] = {"s": "", "t": "", "a": "", "r": ""}

    _set_state(session, experiences=exps)
    await db.commit()
    return {"experiences": exps}


# ============================================================
# Step5 — 自我评价生成
# ============================================================


async def generate_self_eval(db: AsyncSession, *, user_id: str) -> dict[str, Any]:
    session = await get_or_create_session(db, user_id=user_id)
    _ensure_unlocked(session)
    state = session.state_json or {}
    soft = state.get("soft") or {}
    direction = _direction(state)
    profile = await ups.serialize_for_user(db, user_id=user_id)
    education = [e.model_dump() for e in profile.education]
    experiences = state.get("experiences") or []
    skills = ", ".join(soft.get("skills") or [])

    data = await chain.generate_self_eval(
        direction=direction,
        personality=soft.get("personality", ""),
        vision=soft.get("vision", ""),
        skills=skills,
        education_text=_education_text(education),
        experiences_text=_experiences_text(experiences),
    )
    self_eval = data.get("self_eval", "")

    soft2 = dict(soft)
    soft2["selfEval"] = self_eval
    _set_state(session, soft=soft2)
    await db.commit()
    return {"self_eval": self_eval}


# ============================================================
# Step8 — 最终整合 + 渲染 + 入库 + 锁定
# ============================================================


async def generate_resume(
    db: AsyncSession,
    *,
    user_id: str,
    page_preference: str = "two_pages_ok",
    template_id: str | None = None,
) -> dict[str, Any]:
    # 2026-08-24: 体验模式用户只允许从 0 生成 1 份简历。
    from app.core.trial_quota import raise_if_trial_exceeded
    from app.core.feature_quota import check_and_incr_feature_quota
    from app.core.exceptions import FeatureQuotaExceededError

    # 先校验会话与模板，避免无效请求消耗用户额度。
    session = await get_or_create_session(db, user_id=user_id)
    if session.active_resume_id:
        raise ConflictError("简历已生成，不可重复生成")
    template = await template_svc.get_for_generation(db, template_id)

    await raise_if_trial_exceeded(db, user_id=user_id, kind="guided_generate")
    # 2026-09-03：付费档每日 generate 2 次上限
    feature_result = await check_and_incr_feature_quota(
        db, user_id=user_id, kind="guided_generate"
    )
    if feature_result is not None:
        _, msg = feature_result
        raise FeatureQuotaExceededError(msg)

    state = session.state_json or {}
    profile = await ups.serialize_for_user(db, user_id=user_id)
    basic = profile.basic.model_dump()
    socials = [s.model_dump() for s in profile.socials]
    education = [e.model_dump() for e in profile.education]
    awards = profile.awards_text or ""
    experiences = state.get("experiences") or []
    soft = state.get("soft") or {}
    preview = state.get("preview") or {}
    module_order = preview.get("moduleOrder") or None
    field_edits = preview.get("fieldEdits") or {}
    direction = _direction(state)
    skills = ", ".join(soft.get("skills") or [])

    def build_with_template(
        density: str,
        render_career_intention: str,
        render_sections: list[dict[str, Any]],
    ) -> bytes:
        return render_resume_template(
            renderer_key=template.renderer_key,
            config=template.config_json or {},
            basic=basic,
            socials=socials,
            career_intention=render_career_intention,
            sections=render_sections,
            section_order=module_order,
            photo_bytes=photo_bytes if template.supports_photo else None,
            density=density,
        )

    # 0. 证件照（Step6 上传到 OSS 的 URL，下载 bytes 喂给 docx_builder）
    photo = state.get("photo") or {}
    photo_url = photo.get("url") if isinstance(photo, dict) else None
    photo_bytes: bytes | None = None
    if photo_url:
        try:
            photo_bytes = await download_bytes(photo_url)
        except Exception:
            log.exception("guided_photo_download_failed", url=photo_url)
            photo_bytes = None

    # 1. LLM 整合润色
    assembled = await chain.assemble_resume(
        basic_text=_basic_text(basic),
        socials_text=_socials_text(socials),
        direction=direction,
        education_text=_education_text(education),
        experiences_text=_experiences_text(experiences),
        awards=awards,
        skills=skills,
        personality=soft.get("personality", ""),
        vision=soft.get("vision", ""),
        self_eval=soft.get("selfEval", ""),
        module_order=",".join(module_order) if module_order else "",
    )
    career_intention = assembled.get("career_intention", "")
    sections = assembled.get("sections") or []
    career_intention, sections = _apply_preview_edits(
        career_intention, sections, field_edits
    )

    # 2. 1页约束压缩管线（仅 page_preference="one_page" 时启用）
    #    normal → compact → ultra 排版压缩 → LLM 内容精简 → 降级 2 页
    final_career_intention = career_intention
    final_sections = sections
    final_density = "normal"
    compact_applied = False
    content_compacted = False
    downgraded = False
    final_page_count = 0

    if page_preference == "one_page":
        # 依次尝试 normal/compact/ultra 排版，找首个 ≤1 页的版本
        resolved = False
        last_docx: bytes | None = None
        last_density = "normal"
        last_pages = 2
        for density in ("normal", "compact", "ultra"):
            docx_try = build_with_template(
                density, final_career_intention, final_sections
            )
            pages = await count_pdf_pages(docx_try)
            if density != "normal":
                compact_applied = True
            last_docx, last_density, last_pages = docx_try, density, pages
            if pages != -1 and pages <= 1:
                final_docx = docx_try
                final_density = density
                final_page_count = pages
                resolved = True
                log.info(
                    "guided_one_page_resolved",
                    density=density, pages=pages, user_id=user_id,
                )
                break

        if not resolved:
            # 三档排版均 >1 页（或探测失败）→ LLM 内容精简 + ultra 排版
            try:
                compacted = await chain.compact_sections(
                    career_intention=final_career_intention,
                    sections=final_sections,
                )
                new_ci = compacted.get("career_intention", final_career_intention)
                new_secs = compacted.get("sections") or final_sections
                docx_try = build_with_template("ultra", new_ci, new_secs)
                pages = await count_pdf_pages(docx_try)
                content_compacted = True
                final_career_intention = new_ci
                final_sections = new_secs
                final_docx = docx_try
                final_density = "ultra"
                compact_applied = True
                if pages != -1 and pages <= 1:
                    final_page_count = pages
                    log.info("guided_one_page_via_compact_content", pages=pages)
                else:
                    final_page_count = pages if pages != -1 else 2
                    downgraded = True
                    log.info("guided_downgraded_to_two_pages", pages=pages)
            except Exception:
                log.exception("guided_compact_sections_failed", user_id=user_id)
                # LLM 精简失败：用最后一次排版尝试的 docx 降级为 2 页
                if last_docx is not None:
                    final_docx = last_docx
                    final_density = last_density
                    final_page_count = last_pages if last_pages != -1 else 2
                else:
                    final_docx = build_with_template(
                        "ultra", final_career_intention, final_sections
                    )
                    final_density = "ultra"
                    final_page_count = 2
                downgraded = True
    else:
        # two_pages_ok：正常生成，仅记录页数
        final_docx = build_with_template(
            "normal", final_career_intention, final_sections
        )
        final_density = "normal"
        pages = await count_pdf_pages(final_docx)
        final_page_count = pages if pages != -1 else 0

    docx_bytes = final_docx

    # 3. 上传 docx
    ts = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    docx_key = f"resumes/{user_id}/{ts}.docx"
    docx_url = await upload_bytes(
        docx_key,
        docx_bytes,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    # 4. 创建简历记录（source=guided，跳过上传解析管线）
    resume_id = _new_id("r")
    resume = Resume(
        id=resume_id,
        user_id=user_id,
        file_key=docx_key,
        file_url=docx_url,
        file_type="docx",
        file_size=len(docx_bytes),
        source="guided",
        source_kind="guided",
        status=ResumeStatus.PARSED,
        page_count=max(1, final_page_count),
        template_id=template.id,
        template_version=template.version,
        template_snapshot_json={
            "id": template.id,
            "code": template.code,
            "name": template.name,
            "renderer_key": template.renderer_key,
            "config": template.config_json or {},
            "version": template.version,
        },
        parsed_json={
            "career_intention": final_career_intention,
            "sections": final_sections,
            "preview_urls": [],
            "page_count": final_page_count,
            "density": final_density,
        },
    )
    db.add(resume)
    await db.commit()
    await db.refresh(resume)
    log.info(
        "guided_resume_created",
        resume_id=resume_id, user_id=user_id,
        density=final_density, page_count=final_page_count,
        downgraded=downgraded,
    )

    # 5. 渲染 PNG 预览（失败不阻断，前端降级显示 docx 下载）
    try:
        rendered = await render_version_preview(
            version_id=resume_id, docx_bytes=docx_bytes
        )
        preview_urls = rendered.get("preview_urls") or []
        # 用实际渲染的 page_count 覆盖（更准确）
        if rendered.get("page_count"):
            final_page_count = rendered["page_count"]
    except Exception:
        log.exception("guided_preview_render_failed", resume_id=resume_id)
        preview_urls = []

    # 6. 渲染 PDF（失败不阻断）
    download_urls: dict[str, str] = {"docx": docx_url}
    try:
        pdf_bytes = await docx_to_pdf(docx_bytes)
        pdf_key = f"resumes/{user_id}/{ts}.pdf"
        pdf_url = await upload_bytes(pdf_key, pdf_bytes, "application/pdf")
        download_urls["pdf"] = pdf_url
    except Exception:
        log.exception("guided_pdf_render_failed", resume_id=resume_id)

    # 7. 回填 parsed_json（含 preview_urls，供前端 /resumes/{id} 读取）
    resume.parsed_json = {
        **(resume.parsed_json or {}),
        "preview_urls": preview_urls,
        "basic": basic,
        "education": education,
        "experiences": experiences,
        "page_count": final_page_count,
        "density": final_density,
    }
    resume.page_count = max(1, final_page_count)
    await db.commit()

    # 8. 锁定会话
    session.active_resume_id = resume_id
    session.current_node = "STEP8_DONE"
    _set_state(
        session,
        generated={
            "resumeId": resume_id,
            "previewUrls": preview_urls,
            "downloadUrls": download_urls,
            "pageCount": final_page_count,
            "density": final_density,
            "compactApplied": compact_applied,
            "contentCompacted": content_compacted,
            "downgraded": downgraded,
            "templateId": template.id,
            "templateName": template.name,
            "templateVersion": template.version,
            "pagePreference": page_preference,
        },
    )
    await db.commit()
    log.info("guided_session_locked", session_id=session.id, resume_id=resume_id)

    return {
        "resume_id": resume_id,
        "preview_urls": preview_urls,
        "download_urls": download_urls,
        "locked": True,
        "page_count": final_page_count,
        "page_preference": page_preference,
        "compact_applied": compact_applied,
        "content_compacted": content_compacted,
        "downgraded": downgraded,
        "template_id": template.id,
        "template_name": template.name,
        "template_version": template.version,
    }
