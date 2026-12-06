"""Job-matching pipeline orchestrator — 岗位匹配新流程 §子任务2.

薄编排器：只管 phase 推进 + 写 SYSTEM_NOTICE + 阶段消息落库。
不持有 LLM/流式逻辑（LLM 由各 chain 负责，流式由 API 层 SSE 驱动）。

复用 ``job_matching_chat_service._get_owned_job_matching``（ownership 校验
单一 chokepoint）和 ``_new_id``（消息 id 生成），保持阶段消息一致的
归属模型与 id 前缀。
"""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.core.logging import get_logger
from app.models import (
    JobMatching,
    JobMatchingChatMessage,
    JobMatchingChatMessageKind,
    JobMatchingPhase,
)
from app.services.job_matching_chat_service import _get_owned_job_matching, _new_id

log = get_logger("job_matching_orchestrator")


# phase 推进顺序，用于校验不能回退/重复推进。
# status（PENDING/EXTRACTING/ANALYZING/DONE/FAILED）是分析任务执行态，
# 与 phase 正交；phase 在分析任务 DONE 后才开始推进。
_PHASE_ORDER = {
    JobMatchingPhase.ANALYZE.value: 0,
    JobMatchingPhase.RESUME_GENERATE.value: 1,
    JobMatchingPhase.GUIDE_GENERATE.value: 2,
    JobMatchingPhase.APPLICATION_PACK_GENERATE.value: 3,
    JobMatchingPhase.CHAT_OPEN.value: 4,
}


async def advance_phase(
    db: AsyncSession,
    *,
    job_matching_id: str,
    current_user_id: str,
    target_phase: str,
) -> JobMatching:
    """推进 ``jm.phase`` 到 ``target_phase``（不允许回退或重复推进）。

    ownership 校验复用 ``_get_owned_job_matching``（missing 与 not yours 都
    映射到 404）。若当前 phase 顺序 >= target_phase，抛 ConflictError(409)
    防止重复推进或回退——前端依赖 phase 单调推进来驱动自动衔接。
    """
    jm = await _get_owned_job_matching(
        db, job_matching_id=job_matching_id, current_user_id=current_user_id
    )
    current_order = _PHASE_ORDER.get(jm.phase, 0)
    target_order = _PHASE_ORDER.get(target_phase, 0)
    if current_order >= target_order:
        raise ConflictError(
            f"当前阶段 {jm.phase} 不允许推进到 {target_phase}（可能已推进或回退）"
        )
    from_phase = jm.phase
    jm.phase = target_phase
    await db.commit()
    await db.refresh(jm)
    log.info(
        "phase_advanced",
        job_matching_id=job_matching_id,
        from_phase=from_phase,
        to_phase=target_phase,
    )
    return jm


async def emit_system_notice(
    db: AsyncSession,
    *,
    job_matching_id: str,
    content: str,
) -> JobMatchingChatMessage:
    """写一条 SYSTEM_NOTICE 消息（阶段衔接的居中提示）。

    不校验 ownership —— 调用方（各阶段接口）已通过 ``_get_owned_job_matching``
    或 ``advance_phase`` 校验过。role 固定为 assistant（消息属于 AI 侧产出）。
    """
    return await persist_phase_message(
        db,
        job_matching_id=job_matching_id,
        kind=JobMatchingChatMessageKind.SYSTEM_NOTICE.value,
        content=content,
    )


async def persist_phase_message(
    db: AsyncSession,
    *,
    job_matching_id: str,
    kind: str,
    content: str,
    resume_version_id: str | None = None,
    interview_guide_id: str | None = None,
    application_pack_id: str | None = None,
    role: str = "assistant",
) -> JobMatchingChatMessage:
    """落库一条阶段消息（ANALYSIS/RESUME_CARD/GUIDE_CARD/APP_PACK_CARD/SYSTEM_NOTICE）。

    阶段消息写入 ``job_matching_chat_messages`` 表，通过 ``kind`` 字段区分
    渲染组件。``resume_version_id``（兼容字段，值为 Resume.id）/ ``interview_guide_id``
    / ``application_pack_id`` 仅对 RESUME_CARD / GUIDE_CARD / APP_PACK_CARD
    非 NULL，用于卡片关联。
    """
    msg = JobMatchingChatMessage(
        id=_new_id("jmcm"),
        job_matching_id=job_matching_id,
        role=role,
        content=content,
        kind=kind,
        resume_version_id=resume_version_id,
        interview_guide_id=interview_guide_id,
        application_pack_id=application_pack_id,
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)
    return msg


def assert_phase(jm: JobMatching, expected_phase: str) -> None:
    """校验 jm.phase == expected_phase，否则抛 ConflictError(409)。

    供各阶段 SSE 接口在开头校验当前阶段是否允许执行该操作。例如
    analyze/stream 要求 phase=ANALYZE；resume-variants/stream 要求
    phase=RESUME_GENERATE；interview-guide/stream 要求 phase=GUIDE_GENERATE。
    CHAT_OPEN 是流水线只读完成态，没有对应的写接口。
    """
    if jm.phase != expected_phase:
        raise ConflictError(
            f"当前阶段为 {jm.phase}，无法执行此操作（需要 {expected_phase} 阶段）",
            code="invalid_phase",
        )
