"""Application pack service — 岗位网申包 §阶段4.

核心职责：把「主库 UserProfileSource 的 4 类个人源信息快照」+「从新生成
适配简历 LLM 抽取的 2 类匹配信息（experience / self_evaluation）」合并成
一个 ApplicationPack.pack_json，落库并推进 phase。

ApplicationPack 保留 1:N 历史版本。首次生成由用户在方式选择卡片触发独立
SSE；失败重试或网申包自身重新生成由 ``POST /regenerate`` 创建后台任务，
前端通过详情接口轮询状态。匹配右栏不依赖自由对话流。
"""
from __future__ import annotations

import asyncio
import secrets
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.db.session import AsyncSessionLocal
from app.llm.chains.application_pack_extractor import extract_application_pack_data
from app.models import (
    ApplicationPack,
    ApplicationPackGenerationMethod,
    ApplicationPackStatus,
    JobMatching,
    JobMatchingPhase,
    Resume,
    UserProfileSource,
)
from app.schemas.application_pack import (
    ApplicationPackData,
    ApplicationPackListItem,
    ApplicationPackRead,
)
from app.services.job_matching_orchestrator import (
    advance_phase,
    emit_system_notice,
)
from app.services.job_matching_chat_service import _get_owned_job_matching
from app.storage.oss import public_url

log = get_logger("application_pack_service")

_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"


def _new_id() -> str:
    return "ap_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


# ====== 版本标签 ======

async def _next_version_label(db: AsyncSession, *, job_matching_id: str) -> str:
    """根据该匹配下已有 ApplicationPack 数量推导版本标签。

    0 个 -> 首版；之后 -> 迭代V2 / 迭代V3 / ...
    """
    count = await db.scalar(
        select(func.count(ApplicationPack.id)).where(
            ApplicationPack.job_matching_id == job_matching_id
        )
    ) or 0
    if count == 0:
        return "首版"
    return f"迭代V{count + 1}"


# ====== 匹配生成简历解析 ======

async def _resolve_generated_resume(
    db: AsyncSession,
    *,
    jm: JobMatching,
    resume_version_id: str | None,
) -> Resume | None:
    """取生成网申包所依据的独立匹配简历。

    ``resume_version_id`` 仅作为旧客户端兼容字段名，值实际为 ``Resume.id``。
    未指定时取当前匹配下最新的 ``match_generated`` Resume。
    """
    if resume_version_id:
        return await db.scalar(
            select(Resume).where(
                Resume.id == resume_version_id,
                Resume.user_id == jm.user_id,
                Resume.source_matching_id == jm.id,
                Resume.source_kind == "match_generated",
                Resume.deleted_at.is_(None),
            )
        )

    return await db.scalar(
        select(Resume)
        .where(
            Resume.source_matching_id == jm.id,
            Resume.user_id == jm.user_id,
            Resume.source_kind == "match_generated",
            Resume.deleted_at.is_(None),
        )
        .order_by(desc(Resume.created_at))
        .limit(1)
    )


async def _get_pack_resume(
    db: AsyncSession, *, pack: ApplicationPack
) -> Resume | None:
    """读取网申包绑定的独立简历，兼容迁移前保存的字段布局。"""
    resume_id = pack.resume_version_id or pack.resume_id
    if not resume_id:
        return None
    return await db.scalar(
        select(Resume).where(
            Resume.id == resume_id,
            Resume.user_id == pack.user_id,
            Resume.deleted_at.is_(None),
        )
    )


async def _get_source_parsed_json(
    db: AsyncSession, *, generated_resume: Resume, jm: JobMatching
) -> dict[str, Any] | None:
    """返回生成简历的来源简历结构，给网申字段抽取提供骨架。"""
    source_id = generated_resume.source_upload_resume_id or jm.resume_id
    if not source_id or source_id == generated_resume.id:
        return None
    source_resume = await db.get(Resume, source_id)
    return source_resume.parsed_json if source_resume else None


# ====== 主库快照 ======

async def _snapshot_main_blocks(
    db: AsyncSession, *, user_id: str
) -> tuple[dict[str, Any], str | None]:
    """从 UserProfileSource 复制 4 类个人源信息快照。

    返回 ({basic, education, awards, socials}, source_id)；source_id 供
    ApplicationPack.user_profile_source_id 追溯锚（快照副本语义不变，
    源表后续修改不影响历史网申包）。

    主库不存在或字段为空时给空值（不阻塞生成，前端在包详情标红提示）。
    """
    row = await db.scalar(
        select(UserProfileSource).where(UserProfileSource.user_id == user_id)
    )
    if row is None:
        return ({"basic": {}, "education": [], "awards": "", "socials": []}, None)

    blocks = {
        "basic": row.basic_json or {},
        "education": row.education_json or [],
        "awards": row.awards_text or "",
        "socials": row.socials_json or [],
    }
    return (blocks, row.id)


# ====== 创建 PENDING 行 ======

async def create_pending_pack(
    db: AsyncSession,
    *,
    job_matching_id: str,
    user_id: str,
    resume_version_id: str | None = None,
    generation_method: str = "auto",
    screenshot_keys: list[str] | None = None,
) -> ApplicationPack:
    """创建一条 PENDING 的 ApplicationPack 并返回。

    ownership 校验复用 ``_get_owned_job_matching``（missing / not yours -> 404）。
    并发防护：若该匹配下已存在 PENDING/GENERATING/PENDING_FILLING 的包，抛
    ConflictError，避免重复生成（叠加 user 级 inflight_slot 的单 AI 任务约束）。

    generation_method：'auto'（方式B） | 'screenshots'（方式A）。
    screenshot_keys：方式A的上传截图 OSS keys；方式B 必为 None。
    """
    jm = await _get_owned_job_matching(
        db, job_matching_id=job_matching_id, current_user_id=user_id
    )

    # 并发防护：已有进行中的包（含 PENDING_FILLING，方式A等待补充）则拒绝
    inflight = await db.scalar(
        select(ApplicationPack.id).where(
            ApplicationPack.job_matching_id == job_matching_id,
            ApplicationPack.status.in_(
                [
                    ApplicationPackStatus.PENDING.value,
                    ApplicationPackStatus.GENERATING.value,
                    ApplicationPackStatus.PENDING_FILLING.value,
                ]
            ),
        )
    )
    if inflight:
        raise ConflictError(
            "该岗位匹配已有正在生成或待补充的网申包，请等待完成后再试",
            code="appack_inflight",
        )

    generated_resume = await _resolve_generated_resume(
        db, jm=jm, resume_version_id=resume_version_id
    )
    label = await _next_version_label(db, job_matching_id=job_matching_id)

    pack = ApplicationPack(
        id=_new_id(),
        job_matching_id=job_matching_id,
        user_id=user_id,
        resume_id=generated_resume.id if generated_resume else jm.resume_id,
        # 兼容旧 API 字段名；这里保存的也是独立 Resume.id。
        resume_version_id=generated_resume.id if generated_resume else None,
        version_label=label,
        status=ApplicationPackStatus.PENDING.value,
        generation_method=generation_method,
        screenshot_keys=screenshot_keys,
    )
    db.add(pack)
    await db.commit()
    await db.refresh(pack)
    log.info(
        "appack_created_pending",
        pack_id=pack.id,
        job_matching_id=job_matching_id,
        version_label=label,
        resume_version_id=pack.resume_version_id,
        generation_method=generation_method,
        screenshot_count=len(screenshot_keys) if screenshot_keys else 0,
    )
    return pack


# ====== 核心生成逻辑（同步，给定 db session） ======

async def run_generation(
    db: AsyncSession,
    *,
    pack_id: str,
) -> ApplicationPack:
    """执行网申包生成核心逻辑（LLM 抽取 + 主库快照合并 + 落库）。

    同步函数，由两种路径调用：
      - 首版：interview-guide/stream SSE 生成器内联 await
      - 重新生成：后台任务 _run_generation_task 自开 session 调用

    不在此处推进 phase / 发 notice —— 由调用方决定（首版内联需在 SSE 流里
    yield 事件；重新生成后台任务在 CHAT_OPEN 写 notice）。

    失败：标记 status=FAILED + error_message（不抛出，由本函数捕获兜底，
    保证调用方不会因 LLM 异常崩溃）。
    """
    pack = await db.get(ApplicationPack, pack_id)
    if pack is None:
        log.warning("appack_run_missing", pack_id=pack_id)
        raise NotFoundError("网申包不存在", code="appack_not_found")

    pack.status = ApplicationPackStatus.GENERATING.value
    pack.updated_at = datetime.now(timezone.utc)
    await db.commit()

    try:
        jm = await db.get(JobMatching, pack.job_matching_id)
        if jm is None:
            raise RuntimeError("关联的岗位匹配不存在")

        # 1) 主库 4 类快照（来源：UserProfileSource；同时记录 source_id 作追溯锚）
        main, source_id = await _snapshot_main_blocks(db, user_id=pack.user_id)

        # 2) LLM 抽取 experience + self_evaluation（从新生成适配简历）
        experience: list[dict] = []
        self_evaluation = ""
        generated_resume = await _get_pack_resume(db, pack=pack)
        if generated_resume is not None:
            cached = generated_resume.parsed_json or {}
            rewrites = cached.get("rewrites") or []
            paragraphs = cached.get("paragraphs") or []
            # 原简历结构骨架（experiences/projects）作抽取提示
            original_parsed = await _get_source_parsed_json(
                db, generated_resume=generated_resume, jm=jm
            )
            jd_summary = jm.requirement_summary or ""
            try:
                extracted = await extract_application_pack_data(
                    rewrites=rewrites,
                    paragraphs=paragraphs,
                    original_parsed_json=original_parsed,
                    jd_summary=jd_summary,
                )
                experience = extracted.get("experience") or []
                self_evaluation = extracted.get("self_evaluation") or ""
            except Exception as e:
                log.exception("appack_extract_failed", pack_id=pack_id)
                raise RuntimeError(f"网申包经历抽取失败：{type(e).__name__}: {str(e)[:200]}")
        else:
            log.warning("appack_no_generated_resume", pack_id=pack_id)

        # 3) 合并 pack_json + 写入 source_id 追溯锚
        pack.pack_json = {
            "basic": main["basic"],
            "education": main["education"],
            "awards": main["awards"],
            "socials": main["socials"],
            "experience": experience,
            "self_evaluation": self_evaluation,
        }
        pack.user_profile_source_id = source_id
        pack.status = ApplicationPackStatus.DONE.value
        pack.error_message = None
        pack.updated_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(pack)
        log.info(
            "appack_done",
            pack_id=pack_id,
            experience_count=len(experience),
            self_evaluation_len=len(self_evaluation),
        )
        return pack

    except Exception as e:
        # 失败兜底：标记 FAILED，保留 error_message 供前端展示「重新生成」
        await db.rollback()
        pack = await db.get(ApplicationPack, pack_id)
        if pack is not None:
            pack.status = ApplicationPackStatus.FAILED.value
            pack.error_message = f"生成失败：{type(e).__name__}: {str(e)[:300]}"
            pack.updated_at = datetime.now(timezone.utc)
            await db.commit()
        log.warning("appack_run_failed", pack_id=pack_id, error=str(e)[:200])
        # 重新取回以保证返回对象状态正确
        return await db.get(ApplicationPack, pack_id)  # type: ignore[return-value]


# ====== 重新生成（API 路径，后台任务） ======

# 后台任务引用集合，防止被 GC 回收（参考 quickfill_service._translate_tasks）
_bg_tasks: set[asyncio.Task] = set()


async def _run_generation_task(*, pack_id: str, user_id: str) -> None:
    """后台执行网申包生成：自开 session，完成后写 APP_PACK_CARD 消息。

    重新生成场景下 phase 已是 CHAT_OPEN。与 inline SSE 路径一致，持久化
    APP_PACK_CARD 消息（而非 SYSTEM_NOTICE），前端在消息流中渲染卡片。
    失败仅记录日志 + 标记 FAILED + 写 failed 态 APP_PACK_CARD。
    """
    try:
        async with AsyncSessionLocal() as db:
            pack = await run_generation(db, pack_id=pack_id)
            # 持久化 APP_PACK_CARD 消息（与 inline SSE 路径同构）
            from app.models import JobMatchingChatMessageKind
            from app.services.job_matching_orchestrator import persist_phase_message

            if pack.status == ApplicationPackStatus.DONE.value:
                await persist_phase_message(
                    db,
                    job_matching_id=pack.job_matching_id,
                    kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
                    content=f"岗位网申包「{pack.version_label}」已生成",
                    application_pack_id=pack.id,
                )
            else:
                await persist_phase_message(
                    db,
                    job_matching_id=pack.job_matching_id,
                    kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
                    content=f"岗位网申包「{pack.version_label}」生成失败",
                    application_pack_id=pack.id,
                )
    except Exception:
        log.exception("appack_bg_task_failed", pack_id=pack_id)


async def _run_screenshots_generation_task(*, pack_id: str, user_id: str) -> None:
    """后台执行方式A网申包生成（重试场景，phase 已是 CHAT_OPEN）。

    与 _run_generation_task 同构，但调用 run_screenshots_generation。
    生成成功后 pack.status=PENDING_FILLING，前端在消息流看到
    PACK_SUPPLEMENT_CARD 卡片继续补充；用户 PATCH /supplement 后 status=DONE。

    与首版 from-screenshots SSE 路径的差异：首版 phase=APPLICATION_PACK_GENERATE，
    PATCH /supplement 时推进到 CHAT_OPEN；本后台任务路径 phase 已是 CHAT_OPEN，
    PATCH /supplement 不推进 phase（保持 CHAT_OPEN）。
    """
    try:
        async with AsyncSessionLocal() as db:
            pack, missing = await run_screenshots_generation(db, pack_id=pack_id)
            from app.models import JobMatchingChatMessageKind
            from app.services.job_matching_orchestrator import persist_phase_message

            if pack.status == ApplicationPackStatus.PENDING_FILLING.value:
                # 方式A重试也进入补充流程（用户可在消息流补充）
                await persist_phase_message(
                    db,
                    job_matching_id=pack.job_matching_id,
                    kind=JobMatchingChatMessageKind.PACK_SUPPLEMENT_CARD.value,
                    content=f"岗位网申包「{pack.version_label}」待补充（缺 {len(missing)} 项）",
                    application_pack_id=pack.id,
                )
            elif pack.status == ApplicationPackStatus.DONE.value:
                await persist_phase_message(
                    db,
                    job_matching_id=pack.job_matching_id,
                    kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
                    content=f"岗位网申包「{pack.version_label}」已生成",
                    application_pack_id=pack.id,
                )
            else:
                await persist_phase_message(
                    db,
                    job_matching_id=pack.job_matching_id,
                    kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
                    content=f"岗位网申包「{pack.version_label}」生成失败",
                    application_pack_id=pack.id,
                )
    except Exception:
        log.exception("appack_screenshots_bg_task_failed", pack_id=pack_id)


async def regenerate_pack(
    db: AsyncSession,
    *,
    job_matching_id: str,
    user_id: str,
    resume_version_id: str | None = None,
    screenshot_keys: list[str] | None = None,
) -> ApplicationPack:
    """重新生成网申包（迭代 / 失败重试）。

    创建新 PENDING 行（旧包保留历史）+ spawn 后台任务，立即返回 PENDING 行。
    前端轮询 application-packs/{id} 或 latest 直到 DONE/PENDING_FILLING/FAILED。

    - screenshot_keys 非空：方式A重试，generation_method='screenshots'，
      spawn _run_screenshots_generation_task；用户在消息流补充后 PATCH /supplement
    - screenshot_keys 为空：方式B重试，generation_method='auto'，
      spawn _run_generation_task（与原有逻辑一致）
    """
    if screenshot_keys:
        method = ApplicationPackGenerationMethod.SCREENSHOTS.value
        pack = await create_pending_pack(
            db,
            job_matching_id=job_matching_id,
            user_id=user_id,
            resume_version_id=resume_version_id,
            generation_method=method,
            screenshot_keys=screenshot_keys,
        )
        task = asyncio.create_task(
            _run_screenshots_generation_task(pack_id=pack.id, user_id=user_id)
        )
    else:
        method = ApplicationPackGenerationMethod.AUTO.value
        pack = await create_pending_pack(
            db,
            job_matching_id=job_matching_id,
            user_id=user_id,
            resume_version_id=resume_version_id,
            generation_method=method,
        )
        task = asyncio.create_task(_run_generation_task(pack_id=pack.id, user_id=user_id))
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return pack


# ====== 首版生成（interview-guide/stream 内联调用） ======

async def generate_first_pack_inline(
    db: AsyncSession,
    *,
    job_matching_id: str,
    user_id: str,
) -> ApplicationPack:
    """首版生成：仅创建 PENDING 行（不含 run_generation）。

    由 interview-guide/stream SSE 生成器在面试指南 DONE 后调用。调用方负责：
      1. 调用前 advance_phase(APPLICATION_PACK_GENERATE)
      2. 调用本函数拿到 PENDING pack（含 pack_id + version_label）
      3. 发 appack_generating 事件（带 pack_id）
      4. 调 run_generation(pack_id=...) 执行生成
      5. 发 appack_done/failed 事件 + 持久化 APP_PACK_CARD 消息
      6. advance_phase(CHAT_OPEN)

    拆分 create 和 run 两步，让 SSE 流能在 create 后、run 前发带 pack_id 的
    generating 事件，前端据此创建消息流卡片（streaming 态）。
    """
    return await create_pending_pack(
        db, job_matching_id=job_matching_id, user_id=user_id
    )


# ====== 方式A：上传截图识别 ======


def _merge_screenshot_and_main(
    ocr_pack: dict, main: dict
) -> tuple[dict, list[str]]:
    """合并 OCR 识别结果与主库快照。

    合并规则（2026-08-17 调整：6 类系统已知字段不让用户补充）：
      - basic/education/awards/socials/experience/self_evaluation：完全用主库值，
        不合并 OCR 的对应字段，也不加入 missing。原因：这 6 类已在用户主库
        或适配简历里填过，重复让用户补充会拖累体验；OCR 识别到的对应字段
        视为冗余信息丢弃。
      - extra_fields：OCR 识别到的截图特有字段（如期望薪资、可入职时间、
        紧急联系人、求职意向等），是主库没有的，需要用户补充。其中 value
        已识别到非空值的直接保留；value 为空的加入 missing（路径形如
        "extra_fields.期望薪资"）让用户在补充表单里填。

    返回 (merged_pack_json, missing_fields)，missing_fields 是缺失字段路径清单
    （如 ["extra_fields.期望薪资"]），供前端高亮补充。
    """
    merged: dict[str, Any] = {}
    missing: list[str] = []

    # 6 类完全用主库值（用户已在主库/简历填过，不让用户补充）
    merged["basic"] = dict(main.get("basic") or {})
    merged["education"] = list(main.get("education") or [])
    merged["awards"] = main.get("awards") or ""
    merged["socials"] = list(main.get("socials") or [])
    merged["experience"] = list(main.get("experience") or [])
    merged["self_evaluation"] = main.get("self_evaluation") or ""

    # extra_fields：OCR 独有，是主库没有的截图特有字段，需要用户补充
    ocr_extra = ocr_pack.get("extra_fields") or []
    extra_fields: list[dict[str, str]] = (
        ocr_extra if isinstance(ocr_extra, list) else []
    )
    # 推断 missing：OCR 识别到 label 但 value 为空的字段让用户补充
    for ef in extra_fields:
        if not isinstance(ef, dict):
            continue
        label = str(ef.get("label") or "").strip()
        value = str(ef.get("value") or "").strip()
        if label and not value:
            missing.append(f"extra_fields.{label}")
    merged["extra_fields"] = extra_fields
    return merged, missing


def _merge_supplement_payload(
    existing: dict[str, Any],
    incoming: dict[str, Any],
) -> dict[str, Any]:
    """方式A PATCH /supplement 合并策略（2026-08-18 修复）。

    6 类基础信息（basic / education / awards / socials / experience /
    self_evaluation）采用「保留旧值」语义：
      - 入参字段非空 → 用入参值（用户在 PackSupplementCard 表单编辑）
      - 入参字段为空 + 旧值非空 → 保留旧值（避免前端 fetchPack 失败导致空
        packJson 提交覆盖原有非空数据）
      - 入参字段为空 + 旧值也为空 → 用空值
    extra_fields 完全用入参值（用户可编辑字段，以提交为准）。

    basic 字典内每个字段独立判断（避免整字典被覆盖）。
    """
    merged: dict[str, Any] = {}

    # basic：字典，字段级合并
    existing_basic = existing.get("basic") or {}
    incoming_basic = incoming.get("basic") or {}
    merged_basic: dict[str, str] = {}
    if isinstance(existing_basic, dict):
        merged_basic.update({k: v for k, v in existing_basic.items() if v})
    if isinstance(incoming_basic, dict):
        merged_basic.update({k: v for k, v in incoming_basic.items() if v})
    merged["basic"] = merged_basic

    # education：列表 —— 非空列表优先
    existing_edu = existing.get("education") or []
    incoming_edu = incoming.get("education") or []
    if isinstance(incoming_edu, list) and len(incoming_edu) > 0:
        merged["education"] = incoming_edu
    elif isinstance(existing_edu, list) and len(existing_edu) > 0:
        merged["education"] = existing_edu
    else:
        merged["education"] = []

    # awards / self_evaluation：文本 —— 非空字符串优先
    merged["awards"] = (
        incoming.get("awards")
        if incoming.get("awards")
        else (existing.get("awards") or "")
    )
    merged["self_evaluation"] = (
        incoming.get("self_evaluation")
        if incoming.get("self_evaluation")
        else (existing.get("self_evaluation") or "")
    )

    # socials：列表 —— 非空列表优先
    existing_soc = existing.get("socials") or []
    incoming_soc = incoming.get("socials") or []
    if isinstance(incoming_soc, list) and len(incoming_soc) > 0:
        merged["socials"] = incoming_soc
    elif isinstance(existing_soc, list) and len(existing_soc) > 0:
        merged["socials"] = existing_soc
    else:
        merged["socials"] = []

    # experience：列表 —— 非空列表优先
    existing_exp = existing.get("experience") or []
    incoming_exp = incoming.get("experience") or []
    if isinstance(incoming_exp, list) and len(incoming_exp) > 0:
        merged["experience"] = incoming_exp
    elif isinstance(existing_exp, list) and len(existing_exp) > 0:
        merged["experience"] = existing_exp
    else:
        merged["experience"] = []

    # extra_fields：完全用前端值（用户可编辑字段）
    merged["extra_fields"] = incoming.get("extra_fields") or []

    return merged


async def _ocr_screenshot(image_url: str) -> str:
    """单张截图 OCR，复用 job_analyzer 的 _extract_with_paddleocr。

    与 job_matching 流程不同：网申截图不做"是否招聘文案"启发式校验
    （job_matchings._looks_like_job_posting），因为我们就是要识别任意
    网申表单字段。OCR 失败时返回空字符串，由调用方决定是否标记 FAILED。
    """
    from app.llm.chains.job_analyzer import _extract_with_paddleocr

    try:
        result = await _extract_with_paddleocr(image_url)
        return result or ""
    except Exception:
        log.exception("appack_screenshot_ocr_failed", url=image_url[:100])
        return ""


async def run_screenshots_generation(
    db: AsyncSession,
    *,
    pack_id: str,
) -> tuple[ApplicationPack, list[str]]:
    """执行方式A核心生成逻辑：OCR + LLM 分析 + 与主库合并。

    返回 (pack, missing_fields)。pack.status 为 PENDING_FILLING（成功）
    或 FAILED（失败兜底，与 run_generation 同构的不抛出策略）。

    步骤：
      1. 对每张 screenshot_key 调 OCR（串行，避免阿里云 OCR API 限流）
         → 拼接文本（带 "--- 图 N ---" 分隔标记）
      2. LLM 调 extract_application_form_fields（OCR 文本 → 8类 + extra_fields）
      3. 主库 4 类快照 _snapshot_main_blocks
      4. 合并 _merge_screenshot_and_main → (pack_json, missing_fields)
      5. pack.pack_json = merged，status = PENDING_FILLING
         （不推进 phase，由调用方 SSE 流决定；不持久化 PACK_SUPPLEMENT_CARD，
         由调用方负责，保持与 run_generation 同构）
    """
    pack = await db.get(ApplicationPack, pack_id)
    if pack is None:
        log.warning("appack_screenshots_run_missing", pack_id=pack_id)
        raise NotFoundError("网申包不存在", code="appack_not_found")

    pack.status = ApplicationPackStatus.GENERATING.value
    pack.updated_at = datetime.now(timezone.utc)
    await db.commit()

    try:
        jm = await db.get(JobMatching, pack.job_matching_id)
        if jm is None:
            raise RuntimeError("关联的岗位匹配不存在")

        screenshot_keys = pack.screenshot_keys or []
        if not screenshot_keys:
            raise RuntimeError("方式A网申包缺少 screenshot_keys")

        # 1) 逐张 OCR（串行）→ 拼接文本
        ocr_chunks: list[str] = []
        for i, key in enumerate(screenshot_keys, start=1):
            url = public_url(key)
            text = await _ocr_screenshot(url)
            if text:
                ocr_chunks.append(f"--- 图 {i} ---\n{text}")
            else:
                log.warning(
                    "appack_screenshot_ocr_empty",
                    pack_id=pack_id, index=i, key=key[:80],
                )
                ocr_chunks.append(f"--- 图 {i} ---\n（OCR 未识别到文本）")

        ocr_text = "\n\n".join(ocr_chunks)
        if not ocr_text.strip():
            raise RuntimeError("所有截图 OCR 均未识别到文本")

        # 2) 主库 4 类快照（basic/education/awards/socials）
        main, source_id = await _snapshot_main_blocks(db, user_id=pack.user_id)

        # 2.5) 从适配简历 LLM 抽取 experience + self_evaluation（与方式B
        # run_generation 一致），让 main 拥有全部 6 类系统已知信息。
        # 用户已在主库/简历中填过的 6 类字段不再让用户补充，只有 OCR 识别
        # 到的 extra_fields（如期望薪资、可入职时间等截图特有字段）才让
        # 用户补充。
        experience: list[dict] = []
        self_evaluation = ""
        generated_resume = await _get_pack_resume(db, pack=pack)
        if generated_resume is not None:
            cached = generated_resume.parsed_json or {}
            rewrites = cached.get("rewrites") or []
            paragraphs = cached.get("paragraphs") or []
            original_parsed = await _get_source_parsed_json(
                db, generated_resume=generated_resume, jm=jm
            )
            jd_summary = jm.requirement_summary or ""
            try:
                extracted = await extract_application_pack_data(
                    rewrites=rewrites,
                    paragraphs=paragraphs,
                    original_parsed_json=original_parsed,
                    jd_summary=jd_summary,
                )
                experience = extracted.get("experience") or []
                self_evaluation = extracted.get("self_evaluation") or ""
            except Exception as e:
                log.exception(
                    "appack_screenshots_extract_failed", pack_id=pack_id
                )
                raise RuntimeError(
                    f"网申包经历抽取失败：{type(e).__name__}: {str(e)[:200]}"
                )
        else:
            log.warning(
                "appack_screenshots_no_generated_resume", pack_id=pack_id
            )
        # 补齐 main 的 experience / self_evaluation（_snapshot_main_blocks 不含这两类）
        main["experience"] = experience
        main["self_evaluation"] = self_evaluation

        # 3) LLM 分析 OCR 文本（仅用于识别截图特有字段 extra_fields；
        #    6 类主库字段在 _merge_screenshot_and_main 里完全用主库值，
        #    不再让用户补充）
        from app.llm.chains.application_form_extractor import (
            extract_application_form_fields,
        )
        try:
            ocr_pack = await extract_application_form_fields(
                ocr_text=ocr_text,
                main_snapshot=main,
            )
        except Exception as e:
            log.exception("appack_form_extract_failed", pack_id=pack_id)
            raise RuntimeError(
                f"网申包字段映射失败：{type(e).__name__}: {str(e)[:200]}"
            )

        # 4) 合并 OCR + 主库
        merged, missing = _merge_screenshot_and_main(ocr_pack, main)

        # 5) 落库：status=PENDING_FILLING，等用户补充
        pack.pack_json = merged
        pack.user_profile_source_id = source_id
        pack.status = ApplicationPackStatus.PENDING_FILLING.value
        pack.error_message = None
        pack.updated_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(pack)
        log.info(
            "appack_screenshots_pending_filling",
            pack_id=pack_id,
            missing_count=len(missing),
            extra_fields_count=len(merged.get("extra_fields") or []),
        )
        return pack, missing

    except Exception as e:
        # 失败兜底：标记 FAILED，保留 error_message
        await db.rollback()
        pack = await db.get(ApplicationPack, pack_id)
        if pack is not None:
            pack.status = ApplicationPackStatus.FAILED.value
            pack.error_message = f"生成失败：{type(e).__name__}: {str(e)[:300]}"
            pack.updated_at = datetime.now(timezone.utc)
            await db.commit()
        log.warning(
            "appack_screenshots_run_failed",
            pack_id=pack_id, error=str(e)[:200],
        )
        pack = await db.get(ApplicationPack, pack_id)  # type: ignore[assignment]
        return pack, []  # type: ignore[return-value]


async def generate_from_screenshots_inline(
    db: AsyncSession,
    *,
    job_matching_id: str,
    user_id: str,
    screenshot_keys: list[str],
) -> ApplicationPack:
    """方式A首版：仅创建 PENDING 行（不含 run_screenshots_generation）。

    由 from-screenshots SSE 生成器调用。调用方负责：
      1. 调用前 advance_phase(APPLICATION_PACK_GENERATE)（已由 interview-guide/stream 完成）
      2. 调用本函数拿到 PENDING pack（含 pack_id + version_label）
      3. 发 ocr_start 事件
      4. 调 run_screenshots_generation(pack_id=...) 执行 OCR + LLM + 合并
      5. 根据返回 status 发 supplement_ready（PENDING_FILLING）/ appack_failed（FAILED）
      6. 持久化 PACK_SUPPLEMENT_CARD / APP_PACK_CARD 消息
      7. 若 DONE（用户补充后调 supplement_pack 才到这里）→ advance_phase(CHAT_OPEN)
         失败时 advance_phase(CHAT_OPEN) 避免用户卡死

    拆分 create 和 run 两步，让 SSE 流能在 create 后、run 前发 ocr_start 事件。
    """
    return await create_pending_pack(
        db,
        job_matching_id=job_matching_id,
        user_id=user_id,
        generation_method=ApplicationPackGenerationMethod.SCREENSHOTS.value,
        screenshot_keys=screenshot_keys,
    )


async def supplement_pack(
    db: AsyncSession,
    *,
    pack_id: str,
    user_id: str,
    pack_json: dict,
) -> ApplicationPack:
    """方式A用户补充表单后确认生成（PATCH /supplement）。

    前置校验：pack.generation_method == 'screenshots' 且 status == PENDING_FILLING。

    合并策略（2026-08-18 修复）：
      6 类基础信息（basic / education / awards / socials / experience /
      self_evaluation）采用「保留旧值」语义 —— 若前端提交的字段为空 / 空
      列表 / 空字符串，则保留 pack_json 中已有的非空值；只有当旧值也为空
      时才使用前端提交的空值。原因：前端 PackSupplementCard 在 fetchPack
      失败时（catch 静默）pack.value 会保持初始空值，用户点「确认生成」会
      把空 packJson 提交上来，原有的非空数据会被粗暴覆盖丢失。
      extra_fields 完全用前端值（用户唯一可编辑的字段就是它）。

    并发防护：PATCH 前校验 status 仍为 PENDING_FILLING，防重复提交。

    阶段语义：
      - 首版路径（phase=APPLICATION_PACK_GENERATE）：推进到 CHAT_OPEN
      - 重试路径（phase 已是 CHAT_OPEN）：advance_phase 抛 ConflictError，
        try/except 兜底忽略；APP_PACK_CARD 仍持久化（追加新卡片，历史可追溯）

    消息持久化（2026-08-19 修复重复卡片）：
      原地把现有 PACK_SUPPLEMENT_CARD 消息更新为 APP_PACK_CARD（kind +
      content），避免 DB 同时存在两条消息导致前端 reload 后渲染两张重复
      卡片（PackSupplementCard done 态 + ApplicationPackCard done 态）。
      找不到原 PACK_SUPPLEMENT_CARD 消息时（边界：retry 路径无补充卡片 /
      数据不一致）回退到 persist_phase_message 新增一条 APP_PACK_CARD。
    """
    pack = await db.get(ApplicationPack, pack_id)
    if pack is None or pack.user_id != user_id:
        raise NotFoundError("网申包不存在", code="appack_not_found")

    if pack.generation_method != ApplicationPackGenerationMethod.SCREENSHOTS.value:
        raise ConflictError(
            "该网申包不是截图识别生成，不支持补充",
            code="appack_not_screenshots",
        )
    if pack.status != ApplicationPackStatus.PENDING_FILLING.value:
        raise ConflictError(
            f"网申包当前状态 {pack.status} 不可补充（仅 PENDING_FILLING 可补充）",
            code="appack_not_pending_filling",
        )

    # 6 类基础信息采用「保留旧值」语义 —— 防止前端 fetchPack 失败导致
    # 空 packJson 提交后覆盖原有非空数据。extra_fields 完全用前端值
    # （用户可编辑字段，以提交为准）。
    existing = pack.pack_json or {}
    incoming = pack_json or {}
    merged_pack_json = _merge_supplement_payload(existing, incoming)

    pack.pack_json = merged_pack_json
    pack.status = ApplicationPackStatus.DONE.value
    pack.error_message = None
    pack.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(pack)

    # 推进 phase 到 CHAT_OPEN（首版路径：phase 停在 APPLICATION_PACK_GENERATE）。
    # 重试路径 phase 已是 CHAT_OPEN，advance_phase 抛 ConflictError，try/except 兜底。
    try:
        await advance_phase(
            db,
            job_matching_id=pack.job_matching_id,
            current_user_id=user_id,
            target_phase=JobMatchingPhase.CHAT_OPEN.value,
        )
    except ConflictError:
        pass  # 重试路径：phase 已是 CHAT_OPEN，忽略

    # 把现有 PACK_SUPPLEMENT_CARD 消息原地更新为 APP_PACK_CARD（done 态）。
    # 否则 DB 中会同时存在 PACK_SUPPLEMENT_CARD「待补充」+ APP_PACK_CARD
    # 「已生成」两条消息，前端 reload 后会渲染两张卡片（PackSupplementCard
    # done 态 + ApplicationPackCard done 态），内容重复。找不到原消息时
    # （边界：retry 路径无 PACK_SUPPLEMENT_CARD / 数据不一致）回退到新增。
    from app.models import (
        JobMatchingChatMessage,
        JobMatchingChatMessageKind,
    )
    from app.services.job_matching_orchestrator import persist_phase_message

    existing_msg = await db.scalar(
        select(JobMatchingChatMessage).where(
            JobMatchingChatMessage.application_pack_id == pack.id,
            JobMatchingChatMessage.kind
            == JobMatchingChatMessageKind.PACK_SUPPLEMENT_CARD.value,
        )
    )
    if existing_msg is not None:
        existing_msg.kind = JobMatchingChatMessageKind.APP_PACK_CARD.value
        existing_msg.content = f"岗位网申包「{pack.version_label}」已生成"
        await db.commit()
    else:
        await persist_phase_message(
            db,
            job_matching_id=pack.job_matching_id,
            kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
            content=f"岗位网申包「{pack.version_label}」已生成",
            application_pack_id=pack.id,
        )
    log.info(
        "appack_supplement_done",
        pack_id=pack_id,
        extra_fields_count=len((pack_json or {}).get("extra_fields") or []),
    )
    return pack


# ====== 查询 ======

async def _attach_jm_meta(db: AsyncSession, pack: ApplicationPack) -> ApplicationPack:
    """把 jm.company_name / position_title 挂到 pack 上（用临时属性）。

    ApplicationPackRead / ListItem 需要这两个冗余字段。为避免在 ORM 模型上
    加非持久化列，这里复用 SQLAlchemy 实例可任意 setattr 的特性，序列化时
    model_validate 会读取。
    """
    jm = await db.scalar(
        select(JobMatching).where(
            JobMatching.id == pack.job_matching_id,
            JobMatching.user_id == pack.user_id,
        )
    )
    setattr(pack, "_company_name", jm.company_name if jm else None)
    setattr(pack, "_position_title", jm.position_title if jm else None)
    return pack


def _to_read(pack: ApplicationPack) -> ApplicationPackRead:
    data = ApplicationPackData.model_validate(pack.pack_json or {})
    return ApplicationPackRead(
        id=pack.id,
        job_matching_id=pack.job_matching_id,
        user_id=pack.user_id,
        resume_id=pack.resume_id,
        user_profile_source_id=pack.user_profile_source_id,
        resume_version_id=pack.resume_version_id,
        generation_method=pack.generation_method or "auto",
        screenshot_keys=pack.screenshot_keys,
        pack=data,
        version_label=pack.version_label,
        status=pack.status,
        error_message=pack.error_message,
        created_at=pack.created_at,
        updated_at=pack.updated_at,
        company_name=getattr(pack, "_company_name", None),
        position_title=getattr(pack, "_position_title", None),
    )


def _to_list_item(pack: ApplicationPack) -> ApplicationPackListItem:
    return ApplicationPackListItem(
        id=pack.id,
        job_matching_id=pack.job_matching_id,
        version_label=pack.version_label,
        status=pack.status,
        created_at=pack.created_at,
        updated_at=pack.updated_at,
        generation_method=pack.generation_method or "auto",
        company_name=getattr(pack, "_company_name", None),
        position_title=getattr(pack, "_position_title", None),
    )


async def list_packs(
    db: AsyncSession, *, job_matching_id: str, user_id: str
) -> list[ApplicationPack]:
    """某匹配下的网申包列表，按 created_at 倒序（最新在前）。"""
    rows = await db.scalars(
        select(ApplicationPack)
        .where(
            ApplicationPack.job_matching_id == job_matching_id,
            ApplicationPack.user_id == user_id,
        )
        .order_by(desc(ApplicationPack.created_at))
    )
    packs = list(rows.all())
    for p in packs:
        await _attach_jm_meta(db, p)
    return packs


async def get_pack(
    db: AsyncSession, *, pack_id: str, user_id: str
) -> ApplicationPack:
    """获取网申包详情。missing / not yours -> 404。"""
    pack = await db.get(ApplicationPack, pack_id)
    if pack is None or pack.user_id != user_id:
        raise NotFoundError("网申包不存在", code="appack_not_found")
    await _attach_jm_meta(db, pack)
    return pack


async def get_latest_pack(
    db: AsyncSession, *, job_matching_id: str, user_id: str
) -> ApplicationPack | None:
    """某匹配下最新的网申包（按 created_at 倒序第一条）。无则 None。"""
    pack = await db.scalar(
        select(ApplicationPack)
        .where(
            ApplicationPack.job_matching_id == job_matching_id,
            ApplicationPack.user_id == user_id,
        )
        .order_by(desc(ApplicationPack.created_at))
        .limit(1)
    )
    if pack is None:
        return None
    await _attach_jm_meta(db, pack)
    return pack


async def list_user_packs(
    db: AsyncSession, *, user_id: str
) -> list[ApplicationPack]:
    """跨匹配的所有网申包列表（投递专区用），按 created_at 倒序。"""
    rows = await db.scalars(
        select(ApplicationPack)
        .where(ApplicationPack.user_id == user_id)
        .order_by(desc(ApplicationPack.created_at))
    )
    packs = list(rows.all())
    for p in packs:
        await _attach_jm_meta(db, p)
    return packs


def serialize_read(pack: ApplicationPack) -> ApplicationPackRead:
    return _to_read(pack)


def serialize_list_item(pack: ApplicationPack) -> ApplicationPackListItem:
    return _to_list_item(pack)
