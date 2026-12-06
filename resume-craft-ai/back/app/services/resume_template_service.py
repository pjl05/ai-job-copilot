"""Resume template CRUD, validation, seeding and test rendering."""
from __future__ import annotations

import secrets
import string
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.models.resume import Resume
from app.models.resume_template import ResumeTemplate
from app.schemas.resume_template import ResumeTemplateCreate, ResumeTemplateUpdate
from app.services.docx_service import render_version_preview
from app.services.resume_template_renderer import SUPPORTED_RENDERERS, render_resume_template

_ALPHABET = string.ascii_lowercase + string.digits


def _new_id() -> str:
    return "tpl_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


_SEEDS = (
    {
        "id": "tpl_classic_single",
        "code": "classic-single",
        "name": "经典单栏",
        "description": "稳重清晰，适合大多数岗位",
        "category": "general",
        "renderer_key": "classic_single",
        "config_json": {
            "primary_color": "252525",
            "heading_color": "1A1A1A",
            "section_line_color": "CCCCCC",
            "header_align": "center",
            "margin_cm": 2.0,
        },
        "status": "PUBLISHED",
        "is_default": True,
        "sort_order": 10,
        "supports_photo": True,
    },
    {
        "id": "tpl_business_blue",
        "code": "business-blue",
        "name": "商务蓝",
        "description": "蓝色强调标题，适合商业与职能岗位",
        "category": "business",
        "renderer_key": "accent_single",
        "config_json": {
            "primary_color": "315E8A",
            "heading_color": "21415F",
            "section_line_color": "315E8A",
            "header_align": "left",
            "margin_cm": 2.0,
        },
        "status": "PUBLISHED",
        "is_default": False,
        "sort_order": 20,
        "supports_photo": True,
    },
    {
        "id": "tpl_campus_clean",
        "code": "campus-clean",
        "name": "校园清爽",
        "description": "紧凑清爽，适合应届生与技术岗位",
        "category": "campus",
        "renderer_key": "compact_single",
        "config_json": {
            "primary_color": "2F6B59",
            "heading_color": "234F43",
            "section_line_color": "76A696",
            "header_align": "left",
            "margin_cm": 1.5,
        },
        "status": "PUBLISHED",
        "is_default": False,
        "sort_order": 30,
        "supports_photo": True,
    },
)


def validate_renderer(renderer_key: str) -> None:
    if renderer_key not in SUPPORTED_RENDERERS:
        raise ValidationError(
            f"不支持的模板渲染器：{renderer_key}", code="template_renderer_invalid"
        )


async def ensure_seed_templates(db: AsyncSession) -> None:
    changed = False
    has_default = bool(
        await db.scalar(
            select(ResumeTemplate.id).where(ResumeTemplate.is_default.is_(True)).limit(1)
        )
    )
    for item in _SEEDS:
        exists = await db.scalar(
            select(ResumeTemplate.id).where(ResumeTemplate.code == item["code"])
        )
        if exists is None:
            seed = dict(item)
            if has_default and seed.get("is_default"):
                seed["is_default"] = False
            db.add(ResumeTemplate(**seed))
            changed = True
    if changed:
        await db.commit()


async def list_published(db: AsyncSession) -> list[ResumeTemplate]:
    await ensure_seed_templates(db)
    rows = await db.scalars(
        select(ResumeTemplate)
        .where(ResumeTemplate.status == "PUBLISHED")
        .order_by(ResumeTemplate.sort_order, ResumeTemplate.created_at)
    )
    return list(rows)


async def list_admin(db: AsyncSession) -> list[ResumeTemplate]:
    await ensure_seed_templates(db)
    rows = await db.scalars(
        select(ResumeTemplate).order_by(ResumeTemplate.sort_order, ResumeTemplate.created_at)
    )
    return list(rows)


async def get_for_generation(
    db: AsyncSession, template_id: str | None
) -> ResumeTemplate:
    await ensure_seed_templates(db)
    if template_id:
        row = await db.get(ResumeTemplate, template_id)
        if row is None or row.status != "PUBLISHED":
            raise ValidationError("所选简历模板不存在或已下架", code="template_unavailable")
        validate_renderer(row.renderer_key)
        return row
    row = await db.scalar(
        select(ResumeTemplate)
        .where(ResumeTemplate.status == "PUBLISHED", ResumeTemplate.is_default.is_(True))
        .order_by(ResumeTemplate.sort_order)
    )
    if row is None:
        row = await db.scalar(
            select(ResumeTemplate)
            .where(ResumeTemplate.status == "PUBLISHED")
            .order_by(ResumeTemplate.sort_order)
        )
    if row is None:
        raise ValidationError("暂无可用的简历模板", code="template_unavailable")
    validate_renderer(row.renderer_key)
    return row


async def _clear_default(db: AsyncSession, except_id: str | None = None) -> None:
    stmt = update(ResumeTemplate).values(is_default=False)
    if except_id:
        stmt = stmt.where(ResumeTemplate.id != except_id)
    await db.execute(stmt)


async def create(
    db: AsyncSession, *, payload: ResumeTemplateCreate, admin_id: str
) -> ResumeTemplate:
    validate_renderer(payload.renderer_key)
    if await db.scalar(select(ResumeTemplate.id).where(ResumeTemplate.code == payload.code)):
        raise ConflictError("模板编码已存在")
    data = payload.model_dump()
    if data["is_default"]:
        data["status"] = "PUBLISHED"
        await _clear_default(db)
    row = ResumeTemplate(id=_new_id(), created_by=admin_id, **data)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def update_template(
    db: AsyncSession, *, template_id: str, payload: ResumeTemplateUpdate
) -> ResumeTemplate:
    row = await db.get(ResumeTemplate, template_id)
    if row is None:
        raise NotFoundError("简历模板不存在")
    data = payload.model_dump(exclude_unset=True)
    if "renderer_key" in data:
        validate_renderer(data["renderer_key"])
    if data.get("is_default"):
        data["status"] = "PUBLISHED"
        await _clear_default(db, row.id)
    if data.get("status") == "ARCHIVED" and row.is_default:
        raise ConflictError("默认模板不能归档，请先设置其他默认模板")
    if data.get("status") == "DRAFT" and row.is_default:
        raise ConflictError("默认模板不能转为草稿，请先设置其他默认模板")
    for key, value in data.items():
        setattr(row, key, value)
    row.version += 1
    await db.commit()
    await db.refresh(row)
    return row


async def set_default(db: AsyncSession, *, template_id: str) -> ResumeTemplate:
    row = await db.get(ResumeTemplate, template_id)
    if row is None:
        raise NotFoundError("简历模板不存在")
    validate_renderer(row.renderer_key)
    await _clear_default(db, row.id)
    row.is_default = True
    row.status = "PUBLISHED"
    row.version += 1
    await db.commit()
    await db.refresh(row)
    return row


async def delete_draft(db: AsyncSession, *, template_id: str) -> None:
    row = await db.get(ResumeTemplate, template_id)
    if row is None:
        raise NotFoundError("简历模板不存在")
    used = await db.scalar(
        select(func.count()).select_from(Resume).where(Resume.template_id == template_id)
    )
    if row.status != "DRAFT" or used:
        raise ConflictError("已发布或已使用的模板只能归档，不能删除")
    await db.delete(row)
    await db.commit()


async def render_sample(db: AsyncSession, *, template_id: str) -> dict[str, Any]:
    row = await db.get(ResumeTemplate, template_id)
    if row is None:
        raise NotFoundError("简历模板不存在")
    docx = render_resume_template(
        renderer_key=row.renderer_key,
        config=row.config_json or {},
        basic={"name": "张同学", "phone": "138 0000 0000", "email": "hello@example.com", "location": "上海"},
        socials=[{"platform": "GitHub", "account": "github.com/example"}],
        career_intention="产品运营 / 商业分析",
        sections=[
            {"category": "education", "label": "教育背景", "content": "示例大学 · 本科 · 信息管理与信息系统  2022-2026\n主修课程：数据分析、市场营销、数据库"},
            {"category": "project", "label": "项目经历", "content": "校园产品增长项目 | 项目负责人 | 2025.03-2025.06\n• 分析用户反馈并设计增长实验，推动核心功能使用率提升 25%。"},
            {"category": "skill", "label": "技能特长", "content": "Excel、SQL、Python、英语 CET-6"},
            {"category": "summary", "label": "自我评价", "content": "数据敏感，善于将复杂问题拆解为可执行方案。"},
        ],
        section_order=None,
        photo_bytes=None,
        density="normal",
    )
    return await render_version_preview(version_id=f"template-{row.id}-v{row.version}", docx_bytes=docx)
