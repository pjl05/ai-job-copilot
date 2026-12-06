"""ASR (Aliyun NLS one-sentence speech recognition) routes.

V2 module: 简历分析追问对话的语音输入。

Endpoints:
  - POST /api/v1/asr/recognize  multipart/form-data  audio + duration_ms + fmt
                                  -> {"text": "...", "duration_ms": ...}

鉴权复用现有 ``CurrentUser`` 依赖；限流复用 ``RateLimitMiddleware``。
"""
from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from app.core.config import settings
from app.core.deps import CurrentUser
from app.core.logging import get_logger
from app.services.aliyun_asr import AsrConfigError, AsrProviderError, recognize

router = APIRouter(prefix="/asr", tags=["asr"])
log = get_logger(__name__)

_ALLOWED_FORMATS = {"OPUS", "PCM", "WAV", "AMR"}


@router.post("/recognize")
async def recognize_audio(
    audio: UploadFile = File(...),
    duration_ms: int = Form(...),
    fmt: str = Form(default="OPUS"),
    user: CurrentUser = ...,  # noqa: FastAPI dependency
) -> dict:
    """Recognize a short audio clip (≤60s) into text via Aliyun NLS."""
    # ---- input validation -------------------------------------------------
    if duration_ms <= 0:
        raise HTTPException(status_code=400, detail="invalid_duration")
    if duration_ms > settings.asr_max_audio_duration_ms:
        raise HTTPException(status_code=400, detail="audio_too_long")
    fmt_norm = (fmt or "OPUS").upper()
    if fmt_norm not in _ALLOWED_FORMATS:
        raise HTTPException(status_code=400, detail="unsupported_format")

    body = await audio.read(settings.asr_max_audio_bytes + 1)
    if not body:
        raise HTTPException(status_code=400, detail="audio_empty")
    if len(body) > settings.asr_max_audio_bytes:
        raise HTTPException(status_code=400, detail="audio_too_long")

    log.info(
        "asr_recognize_request",
        user_id=user.id,
        size_bytes=len(body),
        duration_ms=duration_ms,
        fmt=fmt_norm,
    )

    # ---- call upstream ----------------------------------------------------
    try:
        text = await recognize(body, fmt=fmt_norm)
    except AsrConfigError as e:
        log.error("asr_recognize_misconfig", exc_type=type(e).__name__)
        raise HTTPException(
            status_code=503,
            detail={"code": "asr_not_configured", "message": "ASR service not configured"},
        ) from e
    except AsrProviderError as e:
        # 上游错误：区分客户端 (4xx) 与服务端 (5xx / timeout)
        if e.status_code == 504:
            log.warning("asr_recognize_timeout", code=e.code)
            raise HTTPException(
                status_code=504,
                detail={"code": "asr_timeout", "message": e.message},
            ) from e
        if e.status_code == 400:
            raise HTTPException(
                status_code=400,
                detail={"code": "asr_rejected", "message": e.message, "provider_code": e.code},
            ) from e
        log.warning("asr_recognize_provider_error", code=e.code, message=e.message)
        raise HTTPException(
            status_code=502,
            detail={"code": "asr_provider_error", "message": e.message, "provider_code": e.code},
        ) from e

    return {"text": text, "duration_ms": duration_ms}