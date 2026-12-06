"""引导式「从0生成简历」端点.

挂 /api/v1 前缀。配额：GET/PATCH /session 纯 DB 免配额（且 GET 非 POST 天然
不计）；其余 POST 端点调用 LLM，由 QuotaMiddleware 计配额（路径不以
/resumes/guided/session|messages 开头，故不被免配额白名单命中）。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.core.deps import CurrentUser, DbSession
from app.schemas.guided_resume import (
    AnalyzeExperienceRequest,
    DirectionsMatchRequest,
    DirectionsMatchResponse,
    DirectionsResponse,
    ExperiencesResponse,
    GenerateRequest,
    GenerateResponse,
    SelfEvalResponse,
    SessionPatchRequest,
    SessionRead,
)
from app.services import guided_resume_service as svc

router = APIRouter(tags=["guided-resume"])


def _to_read(row) -> SessionRead:
    return SessionRead(
        id=row.id,
        user_id=row.user_id,
        current_node=row.current_node,
        state_json=row.state_json or {},
        active_resume_id=row.active_resume_id,
        is_locked=bool(row.active_resume_id),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("/resumes/guided/session", response_model=SessionRead)
async def get_session(user: CurrentUser, db: DbSession) -> SessionRead:
    """取/建会话。前端进入向导时调用：is_locked=true 则跳转简历预览，否则按
    current_node + state_json 断点续作。"""
    row = await svc.get_or_create_session(db, user_id=user.id)
    return _to_read(row)


@router.patch("/resumes/guided/session", response_model=SessionRead)
async def patch_session(
    payload: SessionPatchRequest, user: CurrentUser, db: DbSession
) -> SessionRead:
    """更新步骤节点 / 暂存进度（防抖落库，断点续作）。已锁定则 409。"""
    row = await svc.patch_session(
        db,
        user_id=user.id,
        current_node=payload.current_node,
        state_patch=payload.state_patch,
    )
    return _to_read(row)


@router.post("/resumes/guided/directions", response_model=DirectionsResponse)
async def post_directions(user: CurrentUser, db: DbSession) -> DirectionsResponse:
    """Step2（老端点，保留兼容）：依据教育/专业/主修课程生成个人画像 + 5-8 个投递方向卡片。

    v2 流程请用 POST /resumes/guided/directions/match（意愿优先 + match_score）。
    """
    return await svc.suggest_directions(db, user_id=user.id)


@router.post(
    "/resumes/guided/directions/match", response_model=DirectionsMatchResponse
)
async def post_directions_match(
    payload: DirectionsMatchRequest, user: CurrentUser, db: DbSession
) -> DirectionsMatchResponse:
    """Step2B：基于「用户意愿 + 课程」给出带 match_score 的方向推荐。

    - wishes：用户在 Step2A 自填的意愿（标签 + 自填），可空。
    - courses_text：用户在 Step2B(b) 额外填的课程；空时回退到 profile 主修课。

    写回 state.directions（wishes/options/portrait/wish_*），保留已有 selected。
    """
    return await svc.match_directions(
        db,
        user_id=user.id,
        wishes=payload.wishes,
        courses_text=payload.courses_text,
    )


@router.post(
    "/resumes/guided/experiences/analyze", response_model=ExperiencesResponse
)
async def post_analyze_experience(
    payload: AnalyzeExperienceRequest, user: CurrentUser, db: DbSession
) -> ExperiencesResponse:
    """Step3 兜底①：把粗糙校园经历描述结构化为经历条目并追加。"""
    return await svc.analyze_experience(db, user_id=user.id, raw_text=payload.raw_text)


@router.post(
    "/resumes/guided/experiences/generate", response_model=ExperiencesResponse
)
async def post_generate_experience(
    user: CurrentUser, db: DbSession
) -> ExperiencesResponse:
    """Step3 兜底②：无经历时依据课程/方向生成 2 段项目经历并追加。"""
    return await svc.generate_experience(db, user_id=user.id)


@router.post("/resumes/guided/star", response_model=ExperiencesResponse)
async def post_star(user: CurrentUser, db: DbSession) -> ExperiencesResponse:
    """Step4：对未结构化的经历逐条 STAR 化。"""
    return await svc.starize_experiences(db, user_id=user.id)


@router.post("/resumes/guided/self-eval", response_model=SelfEvalResponse)
async def post_self_eval(user: CurrentUser, db: DbSession) -> SelfEvalResponse:
    """Step5：生成自我评价。"""
    return await svc.generate_self_eval(db, user_id=user.id)


@router.post("/resumes/guided/generate", response_model=GenerateResponse)
async def post_generate(
    payload: GenerateRequest, user: CurrentUser, db: DbSession
) -> GenerateResponse:
    """Step8：整合润色 → docx → PDF/PNG → 入库(source=guided) → 锁定。一次性。

    page_preference="one_page" 时启用 1 页约束压缩管线：normal → compact →
    ultra 排版压缩 → LLM 内容精简 → 仍超页则降级 2 页（最紧凑排版）。
    page_preference="two_pages_ok"（默认）时正常生成不压缩。
    """
    return await svc.generate_resume(
        db,
        user_id=user.id,
        page_preference=payload.page_preference,
        template_id=payload.template_id,
    )


@router.post("/resumes/guided/reset", response_model=SessionRead)
async def post_reset(user: CurrentUser, db: DbSession) -> SessionRead:
    """重置引导会话，回到第 1 步（用于「重新生成」）。

    清空所有进度并解除锁定；已生成的简历记录保留在简历库。
    纯 DB 操作，不计 LLM 配额。
    """
    row = await svc.reset_session(db, user_id=user.id)
    return _to_read(row)
