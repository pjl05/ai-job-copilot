"""Administrator CRUD for resume templates."""
from __future__ import annotations

from fastapi import APIRouter, File, UploadFile, status

from app.core.deps import CurrentAdmin, DbSession
from app.core.exceptions import ValidationError
from app.schemas.resume_template import (
    ResumeTemplateCreate,
    ResumeTemplateRead,
    ResumeTemplateUpdate,
)
from app.services import resume_template_service as svc
from app.storage.oss import upload_bytes

router = APIRouter(prefix="/admin/resume-templates", tags=["admin-resume-templates"])


@router.get("", response_model=list[ResumeTemplateRead])
async def list_templates(
    _admin: CurrentAdmin, db: DbSession
) -> list[ResumeTemplateRead]:
    return [ResumeTemplateRead.model_validate(row) for row in await svc.list_admin(db)]


@router.post("", response_model=ResumeTemplateRead, status_code=status.HTTP_201_CREATED)
async def create_template(
    payload: ResumeTemplateCreate, admin: CurrentAdmin, db: DbSession
) -> ResumeTemplateRead:
    return ResumeTemplateRead.model_validate(
        await svc.create(db, payload=payload, admin_id=admin.id)
    )


@router.put("/{template_id}", response_model=ResumeTemplateRead)
async def update_template(
    template_id: str,
    payload: ResumeTemplateUpdate,
    _admin: CurrentAdmin,
    db: DbSession,
) -> ResumeTemplateRead:
    return ResumeTemplateRead.model_validate(
        await svc.update_template(db, template_id=template_id, payload=payload)
    )


@router.post("/{template_id}/set-default", response_model=ResumeTemplateRead)
async def set_default_template(
    template_id: str, _admin: CurrentAdmin, db: DbSession
) -> ResumeTemplateRead:
    return ResumeTemplateRead.model_validate(
        await svc.set_default(db, template_id=template_id)
    )


@router.post("/{template_id}/thumbnail", response_model=ResumeTemplateRead)
async def upload_thumbnail(
    template_id: str,
    _admin: CurrentAdmin,
    db: DbSession,
    file: UploadFile = File(...),
) -> ResumeTemplateRead:
    allowed = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
    suffix = allowed.get(file.content_type or "")
    if suffix is None:
        raise ValidationError("缩略图仅支持 PNG、JPG 或 WebP")
    content = await file.read()
    if not content or len(content) > 5 * 1024 * 1024:
        raise ValidationError("缩略图不能为空且不能超过 5MB")
    key = f"resume-templates/{template_id}/thumbnail.{suffix}"
    url = await upload_bytes(key, content, file.content_type or "image/png")
    row = await svc.update_template(
        db,
        template_id=template_id,
        payload=ResumeTemplateUpdate(thumbnail_url=url),
    )
    row.thumbnail_key = key
    await db.commit()
    await db.refresh(row)
    return ResumeTemplateRead.model_validate(row)


@router.post("/{template_id}/preview")
async def preview_template(
    template_id: str, _admin: CurrentAdmin, db: DbSession
) -> dict:
    return await svc.render_sample(db, template_id=template_id)


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(
    template_id: str, _admin: CurrentAdmin, db: DbSession
) -> None:
    await svc.delete_draft(db, template_id=template_id)
