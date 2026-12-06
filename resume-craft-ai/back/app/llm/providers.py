"""LLM Provider abstraction.

Single LLM (text) + Vision LLM (multimodal) per provider, all OpenAI-compatible.

支持「平台默认模型 + 用户自定义模型（BYOK）」双模式：
- 请求级通过 `contextvars.ContextVar` 注入 `CustomLLMConfig`（由 `CustomLLMMiddleware` 从请求头解析并负责清理）。
- `get_llm()` 优先读取请求级覆盖配置并从按 `(api_key, base_url, model, ...)` 缓存的客户端池返回实例；否则回退到系统默认 `settings.llm_*`。
- 仅当模型名包含 `deepseek` 时附带 `extra_body={"thinking": {"type": "disabled"}}`，兼容 OpenAI / Qwen / Kimi / Ollama 等模型。
"""
from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlparse, urlunparse

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_openai import ChatOpenAI

from app.core.config import settings

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "0.0.0.0", "::1"})


@dataclass(frozen=True, slots=True)
class CustomLLMConfig:
    """单次请求级自定义 LLM 配置（规范化后）。"""

    base_url: str
    api_key: str
    model: str


_request_llm_override: ContextVar[CustomLLMConfig | None] = ContextVar(
    "_request_llm_override",
    default=None,
)


def is_local_llm_url(url: str) -> bool:
    """判断规范化后的 Base URL 是否指向本机/局域网本地推理服务（如 Ollama / LM Studio）。"""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return host in _LOCAL_HOSTS or host.endswith(".local")


def normalize_llm_base_url(raw_url: str) -> str:
    """校验并规范化 OpenAI 兼容 Base URL。

    - 仅允许 http:// 与 https:// 协议且必须包含合法主机名。
    - 去除首尾空白及末尾多余斜杠，若误贴了 `/chat/completions` 后缀则自动剥离。
    - 若路径为空（如 `https://api.openai.com` 或 `http://localhost:11434`），自动补全 `/v1`；
      若已包含自定义版本路径（如 `/v1`、`/compatible-mode/v1`、`/api/paas/v4`），保留原路径。
    """
    raw = (raw_url or "").strip()
    if not raw:
        raise ValueError("Base URL 不能为空")

    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.netloc or not parsed.hostname:
        raise ValueError("Base URL 必须是合法的 http:// 或 https:// 地址")

    path = (parsed.path or "").rstrip("/")
    if path.endswith("/chat/completions"):
        path = path[: -len("/chat/completions")].rstrip("/")
    if not path:
        path = "/v1"

    return urlunparse((scheme, parsed.netloc, path, "", "", ""))


def parse_custom_llm_headers(
    base_url: str | None,
    api_key: str | None,
    model: str | None,
) -> CustomLLMConfig | None:
    """解析请求头中的自定义模型配置；未启用时返回 None，不合法时抛出 ValueError。"""
    raw_url = (base_url or "").strip()
    raw_key = (api_key or "").strip()
    raw_model = (model or "").strip()

    if not raw_url and not raw_key and not raw_model:
        return None

    if not raw_url:
        raise ValueError("使用自定义 AI 模型时必须填写 Base URL")
    normalized_url = normalize_llm_base_url(raw_url)

    if not raw_model:
        raise ValueError("使用自定义 AI 模型时必须填写模型名称（Model）")

    resolved_key = raw_key
    if not resolved_key:
        if is_local_llm_url(normalized_url):
            # 本地 Ollama / vLLM / LM Studio 通常无需真实鉴权，使用占位 key
            resolved_key = "ollama"
        else:
            raise ValueError("远程自定义 AI 模型必须提供 API Key")

    return CustomLLMConfig(
        base_url=normalized_url,
        api_key=resolved_key,
        model=raw_model,
    )


def set_llm_override(config: CustomLLMConfig | None) -> Token[CustomLLMConfig | None]:
    """设置当前协程上下文的自定义 LLM 覆盖配置，返回用于恢复的 Token。"""
    return _request_llm_override.set(config)


def reset_llm_override(token: Token[CustomLLMConfig | None]) -> None:
    """恢复当前协程上下文的自定义 LLM 覆盖配置。"""
    _request_llm_override.reset(token)


def get_llm_override() -> CustomLLMConfig | None:
    """获取当前请求上下文的自定义 LLM 覆盖配置（未设置则返回 None）。"""
    return _request_llm_override.get()


def has_custom_llm_override() -> bool:
    """当前请求是否启用了合法的自定义 LLM 配置。"""
    return _request_llm_override.get() is not None


def is_llm_configured() -> bool:
    """判断当前请求是否有可用的 LLM（自定义覆盖优先，否则看平台默认 LLM_API_KEY）。"""
    return has_custom_llm_override() or bool(settings.llm_api_key)


def _should_disable_thinking(model: str) -> bool:
    """仅 DeepSeek 系列推理/Flash 模型需要显式关闭 thinking，防止非 DeepSeek 模型 400 报错。"""
    return "deepseek" in (model or "").lower()


def build_chat_openai(
    *,
    api_key: str,
    base_url: str,
    model: str,
    temperature: float,
    max_tokens: int,
    timeout: int = 60,
    max_retries: int = 2,
) -> ChatOpenAI:
    """构建 OpenAI 兼容 ChatOpenAI 实例（统一处理 Base URL 规范化与 DeepSeek extra_body）。"""
    normalized_url = normalize_llm_base_url(base_url)
    kwargs: dict = {
        "api_key": api_key,
        "base_url": normalized_url,
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "timeout": timeout,
        "max_retries": max_retries,
    }
    if _should_disable_thinking(model):
        # deepseek-v4-flash 等模型默认开启 thinking 模式，会把输出预算耗在
        # reasoning_content 上导致 content 为空；仅对 deepseek 模型附带此字段，
        # 避免 OpenAI / Qwen / Kimi / Ollama 等上游返回 400。
        kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
    return ChatOpenAI(**kwargs)


@lru_cache(maxsize=64)
def _get_cached_chat_model(
    api_key: str,
    base_url: str,
    model: str,
    temperature: float,
    max_tokens: int,
) -> ChatOpenAI:
    return build_chat_openai(
        api_key=api_key,
        base_url=base_url,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
    )


def get_llm() -> BaseChatModel:
    """获取当前请求应使用的文本对话 LLM 实例。"""
    override = _request_llm_override.get()
    if override is not None:
        return _get_cached_chat_model(
            override.api_key,
            override.base_url,
            override.model,
            settings.llm_temperature,
            settings.llm_max_tokens,
        )

    if not settings.llm_api_key:
        raise RuntimeError("LLM_API_KEY is not configured")

    return _get_cached_chat_model(
        settings.llm_api_key,
        settings.llm_base_url,
        settings.llm_model,
        settings.llm_temperature,
        settings.llm_max_tokens,
    )


def get_vision_llm() -> BaseChatModel:
    """获取多模态 Vision LLM 实例（若无平台配置且存在自定义覆盖则回退到自定义模型）。"""
    override = _request_llm_override.get()
    if override is not None and not settings.llm_api_key:
        return _get_cached_chat_model(
            override.api_key,
            override.base_url,
            override.model,
            0.2,
            2048,
        )

    if not settings.llm_api_key:
        raise RuntimeError("LLM_API_KEY is not configured")

    return _get_cached_chat_model(
        settings.llm_api_key,
        settings.llm_base_url,
        settings.llm_vision_model,
        0.2,
        2048,
    )
