"""UserProfileSource service — 个人源信息 CRUD.

替代旧 ``quickfill_service`` 中保留为「个人源信息」的 4 类字段操作。
backfill_from_resume 已取消：上传简历不再自动预填信息墙。
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import User, UserProfileSource
from app.schemas.user_profile_source import (
    BasicBlock,
    EducationItem,
    SocialItem,
    UserProfileSourcePatch,
    UserProfileSourceRead,
)

log = get_logger("user_profile_source_service")

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"


def _new_id() -> str:
    return "ups_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


def _serialize(row: UserProfileSource) -> UserProfileSourceRead:
    """ORM 行 → Read schema。"""
    basic = BasicBlock(**(row.basic_json or {}))
    education = [EducationItem(**it) for it in (row.education_json or [])]
    awards = row.awards_text or ""
    socials = [SocialItem(**it) for it in (row.socials_json or [])]
    return UserProfileSourceRead(
        id=row.id,
        user_id=row.user_id,
        basic=basic,
        education=education,
        awards_text=awards,
        socials=socials,
        basic_en=BasicBlock(**(row.basic_en_json or {})) if row.basic_en_json else None,
        education_en=[EducationItem(**it) for it in (row.education_en_json or [])]
            if row.education_en_json else None,
        awards_en=row.awards_en_text,
        socials_en=[SocialItem(**it) for it in (row.socials_en_json or [])]
            if row.socials_en_json else None,
        card_positions=row.card_positions_json or {},
        resume_canvas_positions=row.resume_canvas_positions_json or {},
        avatar_url=row.avatar_url,
        is_complete=bool(row.is_complete),
        incomplete_sections=list_incomplete_sections(
            basic=basic, education=education, awards_text=awards, socials=socials,
        ),
        source=row.source,
        backfilled_field_count=row.backfilled_field_count or 0,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# ====== 完整度判定（2026-08-04 强制补充功能）======

def _basic_complete(basic: BasicBlock) -> bool:
    """基本信息核心字段：name + email + phone + location 都非空。"""
    return all([
        (basic.name or "").strip(),
        (basic.email or "").strip(),
        (basic.phone or "").strip(),
        (basic.location or "").strip(),
    ])


def _education_complete(items: list[EducationItem]) -> bool:
    """教育经历：至少 1 条完整记录（school/degree/start/end 都非空）。

    空记录（用户点了"新增"但没填）不影响判定 —— 只要存在 1 条完整记录即可。
    """
    for it in items:
        if all([
            (it.school or "").strip(),
            (it.degree or "").strip(),
            (it.start or "").strip(),
            (it.end or "").strip(),
        ]):
            return True
    return False


def _awards_complete(awards_text: str) -> bool:
    """个人奖项：trim 后非空即可（不再要求 ≥ 20 字）。"""
    return len((awards_text or "").strip()) > 0


def _socials_complete(items: list[SocialItem]) -> bool:
    """社交账号：至少 1 条完整记录（platform + account 都非空）。

    空记录不影响判定 —— 只要存在 1 条完整记录即可。
    """
    for it in items:
        if all([
            (it.platform or "").strip(),
            (it.account or "").strip(),
        ]):
            return True
    return False


def compute_is_complete(
    *,
    basic: BasicBlock,
    education: list[EducationItem],
    awards_text: str,
    socials: list[SocialItem],
) -> bool:
    """4 类全部核心字段全填才算完整。"""
    return all([
        _basic_complete(basic),
        _education_complete(education),
        _awards_complete(awards_text),
        _socials_complete(socials),
    ])


def list_incomplete_sections(
    *,
    basic: BasicBlock,
    education: list[EducationItem],
    awards_text: str,
    socials: list[SocialItem],
) -> list[str]:
    """返回未补齐的类名列表（按 basic → education → awards → socials 顺序）。
    前端据此打开对应 CardDetailView 并强制补充。
    """
    out: list[str] = []
    if not _basic_complete(basic):
        out.append("basic")
    if not _education_complete(education):
        out.append("education")
    if not _awards_complete(awards_text):
        out.append("awards")
    if not _socials_complete(socials):
        out.append("socials")
    return out


async def get_or_create(db: AsyncSession, *, user_id: str) -> UserProfileSource:
    """读取用户源表，无则懒创建空行。

    信息墙与网申包都会触发：确保不存在的用户也能正常 GET（返回空对象）。
    """
    row = await db.scalar(
        select(UserProfileSource).where(UserProfileSource.user_id == user_id)
    )
    if row is None:
        row = UserProfileSource(
            id=_new_id(),
            user_id=user_id,
            source="manual",
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
        log.info("user_profile_source_created", user_id=user_id, source_id=row.id)
    return row


async def get(db: AsyncSession, *, user_id: str) -> UserProfileSource | None:
    """读取用户源表（无则返回 None，不副作用）。"""
    return await db.scalar(
        select(UserProfileSource).where(UserProfileSource.user_id == user_id)
    )


async def serialize_for_user(db: AsyncSession, *, user_id: str) -> UserProfileSourceRead:
    """get_or_create + serialize。"""
    row = await get_or_create(db, user_id=user_id)
    return _serialize(row)


async def backfill_from_resume(
    db: AsyncSession, *, user_id: str, structured
) -> UserProfileSourceRead:
    """从简历解析结果回填到 personal source 表（2026-09 引入）。

    策略：**只填空字段**。已填值（含用户手动编辑）不被覆盖，尊重用户输入。
    - basic：name/email/phone/location 四个核心字段按字段独立判空
    - education：education_json 为空或全部空记录时整列表填入
    - awards_text：空时用 structured.summary 兜底（自由文本）
    - socials / avatar：简历里没有，跳过（保持手动入口）

    触发时机：analysis_tasks.run_resume_parse 中，analyze_and_store_sections
    + sync_resume_to_knowledge 完成后调用。每次新简历解析都跑一次（幂等：
    已填字段不动，未填字段填上）。
    """
    from app.llm.schemas import ResumeStructured  # 局部导入避免循环

    row = await get_or_create(db, user_id=user_id)
    filled = 0  # 本次回填写入了多少"原本为空"的字段

    # 1) basic：按字段独立判空填入
    basic_dict = dict(row.basic_json or {})
    basic = BasicBlock(**basic_dict)

    bi = structured.basic_info
    if bi is not None:
        if not (basic.name or "").strip() and getattr(bi, "name", None):
            basic_dict["name"] = bi.name
            filled += 1
        if not (basic.email or "").strip() and getattr(bi, "email", None):
            basic_dict["email"] = bi.email
            filled += 1
        if not (basic.phone or "").strip() and getattr(bi, "phone", None):
            basic_dict["phone"] = bi.phone
            filled += 1
        if not (basic.location or "").strip() and getattr(bi, "location", None):
            basic_dict["location"] = bi.location
            filled += 1
    row.basic_json = basic_dict

    # 2) education：整列表为空 / 全部空记录时填入
    current_education = list(row.education_json or [])
    education_all_empty = not current_education or all(
        not (it.get("school") or "").strip() for it in current_education
    )
    if education_all_empty and getattr(structured, "education", None):
        row.education_json = [
            {
                "school": (e.school or ""),
                "degree": (e.degree or ""),
                "major": (e.major or ""),
                "major_courses": "",
                "start": str(e.start_year) if getattr(e, "start_year", None) else "",
                "end": str(e.end_year) if getattr(e, "end_year", None) else "",
                "gpa": "",
            }
            for e in structured.education
        ]
        filled += len(structured.education)

    # 3) awards_text：空时用 summary 兜底（自由文本）
    if not (row.awards_text or "").strip() and getattr(structured, "summary", None):
        row.awards_text = (structured.summary or "").strip()[:2000]
        filled += 1

    # 4) 重算 is_complete（socials 由用户后续手动补，简历里没有）
    row.is_complete = compute_is_complete(
        basic=BasicBlock(**(row.basic_json or {})),
        education=[EducationItem(**it) for it in (row.education_json or [])],
        awards_text=row.awards_text or "",
        socials=[SocialItem(**it) for it in (row.socials_json or [])],
    )

    # 5) 元数据：累计回填字段数（不区分本次 vs 历史）
    row.backfilled_field_count = (row.backfilled_field_count or 0) + filled
    # source 永远 manual（backfill 只是辅助填充，不改变数据所有权）
    row.source = "manual"

    # 6) is_complete → 放行 must_complete_profile（即使还有 socials 缺失，
    #    路由守卫也不再拦截；用知识库中心气泡提示 socials 缺失即可）
    if row.is_complete:
        await db.execute(
            update(User).where(User.id == user_id).values(must_complete_profile=False)
        )

    row.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(row)

    incomplete = list_incomplete_sections(
        basic=BasicBlock(**(row.basic_json or {})),
        education=[EducationItem(**it) for it in (row.education_json or [])],
        awards_text=row.awards_text or "",
        socials=[SocialItem(**it) for it in (row.socials_json or [])],
    )
    log.info(
        "user_profile_source_backfilled",
        user_id=user_id,
        filled_fields=filled,
        is_complete=row.is_complete,
        incomplete_sections=incomplete,
    )
    return _serialize(row)


async def patch(
    db: AsyncSession,
    *,
    user_id: str,
    payload: UserProfileSourcePatch,
) -> UserProfileSourceRead:
    """部分更新：仅当 payload 字段非 None 时写入。

    - basic / education / socials：list/dict 整体覆盖（传 [] 清空）
    - awards_text：字符串赋值（"" 表示清空；None 表示不动）
    - card_positions：dict 整体覆盖
    """
    row = await get_or_create(db, user_id=user_id)

    if payload.basic is not None:
        row.basic_json = payload.basic.model_dump()
    if payload.education is not None:
        row.education_json = [it.model_dump() for it in payload.education]
    if payload.awards_text is not None:
        row.awards_text = payload.awards_text
    if payload.socials is not None:
        row.socials_json = [it.model_dump() for it in payload.socials]
    if payload.card_positions is not None:
        row.card_positions_json = payload.card_positions
    if payload.resume_canvas_positions is not None:
        row.resume_canvas_positions_json = payload.resume_canvas_positions
    if "avatar_url" in payload.model_fields_set:
        row.avatar_url = payload.avatar_url

    # 2026-08-04：每次 PATCH 后重算 is_complete 并写回，
    # 让前端 GET 时可直接读（避免每次重算 4 类）。
    row.is_complete = compute_is_complete(
        basic=BasicBlock(**(row.basic_json or {})),
        education=[EducationItem(**it) for it in (row.education_json or [])],
        awards_text=row.awards_text or "",
        socials=[SocialItem(**it) for it in (row.socials_json or [])],
    )

    row.updated_at = datetime.now(timezone.utc)
    # 2026-08-04：信息填完后，若 4 类核心字段齐全，把 user.must_complete_profile 置 False，
    # 让前端路由守卫放行（不再强制跳 /onboarding/profile）。
    if row.is_complete:
        await db.execute(
            update(User).where(User.id == user_id).values(must_complete_profile=False)
        )
    await db.commit()
    await db.refresh(row)

    # 调试日志：记录完整性判定结果 + 未完成项（便于排查 must_complete_profile 不归零）
    incomplete = list_incomplete_sections(
        basic=BasicBlock(**(row.basic_json or {})),
        education=[EducationItem(**it) for it in (row.education_json or [])],
        awards_text=row.awards_text or "",
        socials=[SocialItem(**it) for it in (row.socials_json or [])],
    )
    log.info(
        "user_profile_source_patched",
        user_id=user_id,
        source_id=row.id,
        fields=[k for k, v in payload.model_dump(exclude_none=True).items()],
        is_complete=row.is_complete,
        incomplete_sections=incomplete,
        must_complete_profile_cleared=row.is_complete,
    )
    return _serialize(row)
