"""LLM 连通性测试接口（供前端「AI 模型设置」弹窗测试自定义模型配置）。"""
from __future__ import annotations

import time

from fastapi import APIRouter
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from app.core.deps import CurrentUser
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.llm.providers import build_chat_openai, parse_custom_llm_headers

router = APIRouter(prefix="/llm", tags=["llm"])
logger = get_logger(__name__)


class LLMTestRequest(BaseModel):
    base_url: str = Field(..., min_length=1, max_length=500)
    api_key: str = Field(..., min_length=1, max_length=500)
    model: str = Field(..., min_length=1, max_length=200)
    full_url: bool = False


class LLMTestResponse(BaseModel):
    ok: bool
    message: str
    model: str
    normalized_base_url: str
    latency_ms: int | None = None


@router.post("/test", response_model=LLMTestResponse)
async def test_custom_llm_connection(
    payload: LLMTestRequest,
    current_user: CurrentUser,
) -> LLMTestResponse:
    """使用用户传入的自定义模型参数发起一次极简测试对话，验证连通性与鉴权。"""
    try:
        config = parse_custom_llm_headers(
            payload.base_url,
            payload.api_key,
            payload.model,
            full_url=payload.full_url,
        )
    except ValueError as exc:
        raise AppException(str(exc), status_code=400, code="invalid_llm_config") from exc

    if config is None:
        raise AppException("请填写完整的模型配置", status_code=400, code="invalid_llm_config")

    client = build_chat_openai(
        api_key=config.api_key,
        base_url=config.base_url,
        model=config.model,
        temperature=0.0,
        max_tokens=32,
        timeout=20,
        max_retries=0,
        full_url=config.full_url,
    )

    async_http_client = getattr(client, "http_async_client", None)
    sync_http_client = getattr(client, "http_client", None)

    start = time.perf_counter()
    try:
        resp = await client.ainvoke([HumanMessage(content="Reply with OK.")])
        latency_ms = int((time.perf_counter() - start) * 1000)
        content = (getattr(resp, "content", None) or "").strip()
        logger.info(
            "custom_llm_test_success",
            user_id=current_user.id,
            model=config.model,
            base_url=config.base_url,
            full_url=config.full_url,
            latency_ms=latency_ms,
        )
        preview = content[:80] if content else "OK"
        return LLMTestResponse(
            ok=True,
            message=f"连接成功（响应：{preview}）",
            model=config.model,
            normalized_base_url=config.base_url,
            latency_ms=latency_ms,
        )
    except Exception as exc:  # noqa: BLE001
        latency_ms = int((time.perf_counter() - start) * 1000)
        # 脱敏异常信息，确保不会回显任何可能的密钥片段
        raw_msg = str(exc)
        if config.api_key:
            raw_msg = raw_msg.replace(config.api_key, "***")
        logger.warning(
            "custom_llm_test_failed",
            user_id=current_user.id,
            model=config.model,
            base_url=config.base_url,
            full_url=config.full_url,
            exc_type=type(exc).__name__,
        )
        return LLMTestResponse(
            ok=False,
            message=f"连接失败（{type(exc).__name__}）：{raw_msg[:200]}",
            model=config.model,
            normalized_base_url=config.base_url,
            latency_ms=latency_ms,
        )
    finally:
        if async_http_client is not None:
            await async_http_client.aclose()
        if sync_http_client is not None:
            sync_http_client.close()
