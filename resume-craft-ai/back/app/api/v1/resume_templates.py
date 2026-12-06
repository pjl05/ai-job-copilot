"""Published resume templates visible to signed-in users."""
from fastapi import APIRouter

from app.core.deps import CurrentUser, DbSession
from app.schemas.resume_template import ResumeTemplateRead
from app.services import resume_template_service as svc

router = APIRouter(prefix="/resume-templates", tags=["resume-templates"])


@router.get("", response_model=list[ResumeTemplateRead])
async def list_resume_templates(
    _user: CurrentUser, db: DbSession
) -> list[ResumeTemplateRead]:
    return [ResumeTemplateRead.model_validate(row) for row in await svc.list_published(db)]
