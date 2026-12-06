"""Application pack routes — 岗位网申包 §阶段6.

8 个接口。新匹配流程由用户在适配简历完成后直接触发自动生成；截图识别和
补充端点继续保留，用于兼容既有数据与旧入口：

  GET  /job-matchings/{id}/application-packs            某匹配下的网申包列表
  GET  /job-matchings/{id}/application-packs/latest    最新版网申包（无则 404）
  POST /job-matchings/{id}/application-packs/auto-generate (SSE) 方式B首版生成
  POST /job-matchings/{id}/application-packs/from-screenshots (SSE) 方式A首版生成
  POST /job-matchings/{id}/application-packs/regenerate 重新生成（后台异步）
       -> 201 ApplicationPackRead(status=GENERATING)，前端轮询 {id} 直到 DONE
  GET  /application-packs/{pack_id}                     网申包详情
  GET  /application-packs                              跨匹配的所有网申包（投递专区用）
  PATCH /application-packs/{pack_id}/supplement       方式A用户补充表单

配额：POST /job-matchings/* 已被 QuotaMiddleware 计入 AI 配额（与匹配聊天同
前缀）；GET/PATCH 接口为纯 DB 不计配额。ownership 在 service 层强制
（missing / not yours -> 404，不泄露存在性）。
"""
from __future__ import annotations

from fastapi import APIRouter, status
from fastapi.responses import StreamingResponse

from app.core.concurrency import acquire_inflight_slot, release_inflight_slot
from app.core.deps import CurrentUser, DbSession
from app.core.exceptions import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.models import (
    ApplicationPackStatus,
    JobMatchingChatMessageKind,
    JobMatchingPhase,
)
from app.schemas.application_pack import (
    ApplicationPackListItem,
    ApplicationPackRead,
    ApplicationPackRegenerateRequest,
    ApplicationPackSupplementRequest,
    FromScreenshotsRequest,
)
from app.services import application_pack_service as appack
from app.services.job_matching_chat_service import (
    _get_owned_job_matching,
    _sse,
)
from app.services.job_matching_orchestrator import (
    advance_phase,
    assert_phase,
    persist_phase_message,
)

log = get_logger("application_packs_routes")

router = APIRouter(tags=["application-packs"])


# ============================================================
# 某匹配下的网申包
# ============================================================

@router.get(
    "/job-matchings/{job_matching_id}/application-packs",
    response_model=list[ApplicationPackListItem],
)
async def list_packs_by_matching(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> list[ApplicationPackListItem]:
    """某岗位匹配下的网申包列表，按 created_at 倒序（最新在前）。"""
    packs = await appack.list_packs(db, job_matching_id=job_matching_id, user_id=user.id)
    return [appack.serialize_list_item(p) for p in packs]


@router.get(
    "/job-matchings/{job_matching_id}/application-packs/latest",
    response_model=ApplicationPackRead,
)
async def get_latest_pack_by_matching(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> ApplicationPackRead:
    """某匹配下最新的网申包。无则 404（前端据此显示「尚未生成」）。"""
    pack = await appack.get_latest_pack(db, job_matching_id=job_matching_id, user_id=user.id)
    if pack is None:
        raise NotFoundError("该岗位匹配尚未生成网申包", code="appack_not_found")
    return appack.serialize_read(pack)


@router.post(
    "/job-matchings/{job_matching_id}/application-packs/regenerate",
    response_model=ApplicationPackRead,
    status_code=status.HTTP_201_CREATED,
)
async def regenerate_pack(
    job_matching_id: str,
    payload: ApplicationPackRegenerateRequest,
    user: CurrentUser,
    db: DbSession,
) -> ApplicationPackRead:
    """重新生成网申包（迭代 / 失败重试）。

    创建新 PENDING 行（旧包保留历史）+ 后台异步执行 LLM 抽取，立即返回
    status=GENERATING 的 pack。前端轮询 ``GET /application-packs/{id}`` 或
    ``/latest`` 直到 DONE/FAILED；后台任务完成后写 SYSTEM_NOTICE，供结果区
    下次读取历史消息时展示。

    screenshot_keys 扩展（2026-08-17）：
      - 非空 → 创建 generation_method='screenshots' 的 PENDING 包，
        走方式A后台任务（_run_screenshots_generation_task）；
        用户在消息流 PACK_SUPPLEMENT_CARD 卡片补充后 PATCH /supplement
      - 为空 → 按原 generation_method 重试（auto 走方式B；screenshots
        沿用原包 screenshot_keys 走方式A，service 层处理）
    """
    pack = await appack.regenerate_pack(
        db,
        job_matching_id=job_matching_id,
        user_id=user.id,
        resume_version_id=payload.resume_version_id,
        screenshot_keys=payload.screenshot_keys,
    )
    return appack.serialize_read(pack)


# ============================================================
# 用户主动生成
# ============================================================


@router.post(
    "/job-matchings/{job_matching_id}/application-packs/auto-generate",
)
async def auto_generate_pack(
    job_matching_id: str,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    """用户主动触发自动生成岗位网申包。

    匹配简历应用完成后即可调用，与面试指南是否生成无关：

      1. acquire_inflight_slot（user 级单 AI 任务约束）
      2. create PENDING pack (generation_method='auto')
      3. yield appack_generating {pack_id, version_label}
      4. run_generation（主库快照 + LLM 抽取 experience/self_evaluation）
      5. DONE/FAILED → persist APP_PACK_CARD + yield 对应结果
      6. yield done
    """
    return StreamingResponse(
        _auto_generate_stream_gen(db, job_matching_id=job_matching_id, user=user),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _auto_generate_stream_gen(db, *, job_matching_id: str, user):
    user_id = user.id
    jm = await _get_owned_job_matching(
        db, job_matching_id=job_matching_id, current_user_id=user_id
    )
    allowed_phases = {
        JobMatchingPhase.GUIDE_GENERATE.value,
        JobMatchingPhase.APPLICATION_PACK_GENERATE.value,
        JobMatchingPhase.CHAT_OPEN.value,
    }
    if jm.phase not in allowed_phases:
        yield _sse("error", {"message": "请先完成匹配简历生成"})
        return

    acquired = await acquire_inflight_slot(user_id)
    if not acquired:
        yield _sse("error", {"message": "您已有正在进行的 AI 任务，请等待完成后再试。"})
        return

    pack_id: str | None = None
    try:
        # Step 1: create PENDING pack → 拿到 pack_id + version_label
        pack = await appack.generate_first_pack_inline(
            db, job_matching_id=job_matching_id, user_id=user_id
        )
        pack_id = pack.id
        yield _sse("appack_generating", {
            "phase": jm.phase,
            "pack_id": pack.id,
            "version_label": pack.version_label,
        })

        # Step 2: 执行生成（含一次 LLM 抽取调用）
        pack = await appack.run_generation(db, pack_id=pack.id)

        if pack.status == ApplicationPackStatus.DONE.value:
            await persist_phase_message(
                db,
                job_matching_id=job_matching_id,
                kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
                content=f"岗位网申包「{pack.version_label}」已生成",
                application_pack_id=pack.id,
            )
            yield _sse("appack_done", {
                "pack_id": pack.id,
                "version_label": pack.version_label,
                "phase": jm.phase,
            })
        else:
            await persist_phase_message(
                db,
                job_matching_id=job_matching_id,
                kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
                content=f"岗位网申包「{pack.version_label}」生成失败",
                application_pack_id=pack.id,
            )
            yield _sse("appack_failed", {
                "pack_id": pack.id,
                "version_label": pack.version_label,
                "message": pack.error_message or "生成失败",
                "phase": jm.phase,
            })
    except Exception as e:
        log.exception(
            "appack_auto_generate_failed",
            job_matching_id=job_matching_id,
        )
        yield _sse("appack_failed", {
            "message": str(e)[:200],
            "phase": jm.phase,
        })
    finally:
        # 即使异常退出也要写 done 事件，前端据此关闭 EventSource
        yield _sse("done", {
            "pack_id": pack_id,
            "phase": jm.phase,
        })
        await release_inflight_slot(user_id)


@router.post(
    "/job-matchings/{job_matching_id}/application-packs/from-screenshots",
)
async def from_screenshots_pack(
    job_matching_id: str,
    payload: FromScreenshotsRequest,
    user: CurrentUser,
    db: DbSession,
) -> StreamingResponse:
    """方式A首版生成（SSE）：用户在 PACK_METHOD_CHOICE 卡片点选「上传截图识别」。

    前置：phase=APPLICATION_PACK_GENERATE。流程：

      1. acquire_inflight_slot
      2. create PENDING pack (generation_method='screenshots',
         screenshot_keys=payload.screenshot_keys)
      3. yield ocr_start {pack_id, version_label, total}
      4. run_screenshots_generation（OCR 串行 + LLM 分析 + 与主库合并）
         注：当前实现整体串行阻塞，SSE 流无法 yield 每张 OCR 进度。
         后续如需细化，可重构 service 层暴露 per-image 回调。
      5. PENDING_FILLING → persist PACK_SUPPLEMENT_CARD + yield supplement_ready
         （不推进 phase，等用户补充后 PATCH /supplement 推进 CHAT_OPEN）
         DONE → advance_phase(CHAT_OPEN) + APP_PACK_CARD + appack_done（无缺失场景）
         FAILED → advance_phase(CHAT_OPEN) + APP_PACK_CARD(failed) + appack_failed
      6. yield done
    """
    return StreamingResponse(
        _from_screenshots_stream_gen(
            db, job_matching_id=job_matching_id, user=user,
            screenshot_keys=payload.screenshot_keys,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _from_screenshots_stream_gen(
    db, *, job_matching_id: str, user, screenshot_keys: list[str]
):
    user_id = user.id
    jm = await _get_owned_job_matching(
        db, job_matching_id=job_matching_id, current_user_id=user_id
    )
    try:
        assert_phase(jm, JobMatchingPhase.APPLICATION_PACK_GENERATE.value)
    except ConflictError as e:
        yield _sse("error", {"message": e.message})
        return

    if not screenshot_keys:
        yield _sse("error", {"message": "未上传网申界面截图"})
        return

    acquired = await acquire_inflight_slot(user_id)
    if not acquired:
        yield _sse("error", {"message": "您已有正在进行的 AI 任务，请等待完成后再试。"})
        return

    # 标记是否已推进 phase，决定 done 事件里 phase 字段
    phase_advanced = False
    pack_id: str | None = None
    try:
        # Step 1: create PENDING pack (generation_method='screenshots')
        pack = await appack.generate_from_screenshots_inline(
            db,
            job_matching_id=job_matching_id,
            user_id=user_id,
            screenshot_keys=screenshot_keys,
        )
        pack_id = pack.id
        yield _sse("ocr_start", {
            "phase": JobMatchingPhase.APPLICATION_PACK_GENERATE.value,
            "pack_id": pack.id,
            "version_label": pack.version_label,
            "total": len(screenshot_keys),
        })

        # Step 2: OCR 串行 + LLM 分析 + 与主库合并（service 层封装，
        # SSE 流期间不发 ocr_progress —— 后续如需细化可重构 service 暴露回调）
        pack, missing = await appack.run_screenshots_generation(db, pack_id=pack.id)

        # Step 3: 根据结果分支处理
        if pack.status == ApplicationPackStatus.PENDING_FILLING.value:
            # 待补充：phase 停在 APPLICATION_PACK_GENERATE，等用户补充
            await persist_phase_message(
                db,
                job_matching_id=job_matching_id,
                kind=JobMatchingChatMessageKind.PACK_SUPPLEMENT_CARD.value,
                content=f"岗位网申包「{pack.version_label}」待补充（缺 {len(missing)} 项）",
                application_pack_id=pack.id,
            )
            yield _sse("supplement_ready", {
                "pack_id": pack.id,
                "version_label": pack.version_label,
                "missing_fields": missing,
                "phase": JobMatchingPhase.APPLICATION_PACK_GENERATE.value,
            })
        elif pack.status == ApplicationPackStatus.DONE.value:
            # 极端场景：所有字段都从主库填充好，无缺失（实际很少见）
            try:
                await advance_phase(
                    db,
                    job_matching_id=job_matching_id,
                    current_user_id=user_id,
                    target_phase=JobMatchingPhase.CHAT_OPEN.value,
                )
                phase_advanced = True
            except ConflictError:
                pass
            await persist_phase_message(
                db,
                job_matching_id=job_matching_id,
                kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
                content=f"岗位网申包「{pack.version_label}」已生成",
                application_pack_id=pack.id,
            )
            yield _sse("appack_done", {
                "pack_id": pack.id,
                "version_label": pack.version_label,
                "phase": JobMatchingPhase.CHAT_OPEN.value,
            })
        else:
            # FAILED：兜底推进 CHAT_OPEN
            try:
                await advance_phase(
                    db,
                    job_matching_id=job_matching_id,
                    current_user_id=user_id,
                    target_phase=JobMatchingPhase.CHAT_OPEN.value,
                )
                phase_advanced = True
            except ConflictError:
                pass
            await persist_phase_message(
                db,
                job_matching_id=job_matching_id,
                kind=JobMatchingChatMessageKind.APP_PACK_CARD.value,
                content=f"岗位网申包「{pack.version_label}」生成失败",
                application_pack_id=pack.id,
            )
            yield _sse("appack_failed", {
                "pack_id": pack.id,
                "version_label": pack.version_label,
                "message": pack.error_message or "生成失败",
                "phase": JobMatchingPhase.CHAT_OPEN.value,
            })
    except Exception as e:
        log.exception(
            "appack_from_screenshots_failed",
            job_matching_id=job_matching_id,
        )
        try:
            await advance_phase(
                db,
                job_matching_id=job_matching_id,
                current_user_id=user_id,
                target_phase=JobMatchingPhase.CHAT_OPEN.value,
            )
            phase_advanced = True
        except ConflictError:
            pass
        yield _sse("appack_failed", {
            "message": str(e)[:200],
            "phase": JobMatchingPhase.CHAT_OPEN.value,
        })
    finally:
        yield _sse("done", {
            "pack_id": pack_id,
            "phase": JobMatchingPhase.CHAT_OPEN.value if phase_advanced else jm.phase,
        })
        await release_inflight_slot(user_id)


# ============================================================
# 跨匹配的网申包（投递专区用）
# ============================================================

# 注意：/application-packs（list）必须声明在 /application-packs/{pack_id} 之前，
# 否则 FastAPI 会把 "application-packs" 后的空段当作 pack_id。
@router.get(
    "/application-packs",
    response_model=list[ApplicationPackListItem],
)
async def list_user_packs(
    user: CurrentUser,
    db: DbSession,
) -> list[ApplicationPackListItem]:
    """跨匹配的所有网申包列表（投递专区用），按 created_at 倒序。"""
    packs = await appack.list_user_packs(db, user_id=user.id)
    return [appack.serialize_list_item(p) for p in packs]


@router.get(
    "/application-packs/{pack_id}",
    response_model=ApplicationPackRead,
)
async def get_pack(
    pack_id: str,
    user: CurrentUser,
    db: DbSession,
) -> ApplicationPackRead:
    """网申包详情。missing / not yours -> 404。"""
    pack = await appack.get_pack(db, pack_id=pack_id, user_id=user.id)
    return appack.serialize_read(pack)


# ============================================================
# 方式A补充表单
# ============================================================


@router.patch(
    "/application-packs/{pack_id}/supplement",
    response_model=ApplicationPackRead,
)
async def supplement_pack(
    pack_id: str,
    payload: ApplicationPackSupplementRequest,
    user: CurrentUser,
    db: DbSession,
) -> ApplicationPackRead:
    """方式A用户补充表单后确认生成。

    前置校验（service 层强制）：
      - pack.generation_method == 'screenshots'
      - pack.status == PENDING_FILLING
      - pack.user_id == user.id

    流程（service 层封装完整）：
      1. payload.pack_json 覆盖 pack.pack_json（前端已合并 OCR + 主库 + 用户补充）
      2. pack.status = DONE
      3. advance_phase → CHAT_OPEN（首版路径；重试路径已 CHAT_OPEN，try/except 兜底）
      4. 原地把现有 PACK_SUPPLEMENT_CARD 消息更新为 APP_PACK_CARD（done 态），
         避免消息流出现两张重复卡片；找不到原消息时回退新增 APP_PACK_CARD
      5. return ApplicationPackRead（done 态，前端据此把 PACK_SUPPLEMENT_CARD
         消息原地替换为 APP_PACK_CARD 渲染）

    不计 AI 配额（纯 DB 更新 + phase 推进）。
    """
    pack = await appack.supplement_pack(
        db,
        pack_id=pack_id,
        user_id=user.id,
        pack_json=payload.pack_json.model_dump(),
    )
    return appack.serialize_read(pack)
