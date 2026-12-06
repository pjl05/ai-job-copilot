import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_DEFAULT_SECRET_KEYS = {"change-me", "change-me-to-a-random-32-byte-hex-string"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    env: Literal["development", "staging", "production", "test"] = "development"
    app_name: str = "ResumeDNA API"
    debug: bool = True
    log_level: str = "INFO"
    sql_echo: bool = False
    api_v1_prefix: str = "/api/v1"
    allowed_origins: str = "http://localhost:3000"

    secret_key: str = Field(default_factory=lambda: secrets.token_hex(32))
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440

    @model_validator(mode="after")
    def _block_placeholder_secrets_in_prod(self) -> "Settings":
        if self.env == "production" and self.secret_key in _DEFAULT_SECRET_KEYS:
            raise ValueError(
                "SECRET_KEY must be set to a real value in production. "
                "Set SECRET_KEY env var to a random 64-char hex string."
            )
        return self

    database_url: str = "mysql+aiomysql://root:password@localhost:3306/resumedna"
    database_url_sync: str = "mysql+pymysql://root:password@localhost:3306/resumedna"
    redis_url: str = "redis://localhost:6379/0"

    aliyun_oss_access_key_id: str = ""
    aliyun_oss_access_key_secret: str = ""
    aliyun_oss_bucket: str = "resumedna-files"
    aliyun_oss_endpoint: str = "oss-cn-hangzhou.aliyuncs.com"
    aliyun_oss_region: str = "cn-hangzhou"
    aliyun_oss_sts_role_arn: str = ""

    aliyun_ocr_endpoint: str = "ocr-api.cn-hangzhou.aliyuncs.com"
    aliyun_ocr_access_key_id: str = ""
    aliyun_ocr_access_key_secret: str = ""
    # Module 6 / task 6-2: extracted from hard-coded values in
    # _extract_with_paddleocr so timeouts and region can be tuned via
    # .env instead of code changes.
    aliyun_ocr_region: str = "cn-hangzhou"
    aliyun_ocr_timeout_seconds: int = 30
    # NOTE: aliyun_ocr_connect_timeout_seconds / aliyun_ocr_read_timeout_seconds
    # used to be passed as kwargs to AcsClient(__init__) but aliyunsdkcore 1.x
    # doesn't accept those kwargs (TypeError on construction). The end-to-end
    # timeout is now enforced solely by `asyncio.wait_for` wrapping the
    # SDK call inside `asyncio.to_thread` — see job_analyzer.py. The
    # settings are kept here (no longer referenced) so old .env files
    # don't cause pydantic-settings to error out.
    aliyun_ocr_connect_timeout_seconds: int = 10
    aliyun_ocr_read_timeout_seconds: int = 30

    aliyun_nls_app_key: str = ""  # 智能语音交互项目 AppKey
    aliyun_nls_token: str = ""
    aliyun_nls_endpoint: str = "wss://nls-gateway-cn-hangzhou.aliyuncs.com/ws/v1"
    # 新增：服务端 OpenAPI 凭证（RAM 子账号 AK/SK）+ 地域 + Token 缓存 TTL（仅服务端用，前端不接触）
    aliyun_nls_access_key_id: str = ""      # RAM 子账号 AccessKey ID（OpenAPI 调用身份）
    aliyun_nls_access_key_secret: str = ""  # RAM 子账号 AccessKey Secret
    aliyun_nls_region: str = "cn-shanghai"
    aliyun_nls_token_ttl_seconds: int = 23 * 3600  # 官方 ~24h，留 1h 缓冲
    # 简历分析追问对话的语音输入（one-sentence ASR via NLS REST）
    asr_rate_limit_requests: int = 30              # 每用户每分钟允许识别次数
    asr_max_audio_bytes: int = 2 * 1024 * 1024     # 2MB（官方一句话识别文件大小上限）
    asr_max_audio_duration_ms: int = 60_000        # 60s（官方一句话识别时长上限）
    asr_request_timeout_seconds: int = 12          # 单次识别端到端超时

    llm_provider: Literal["deepseek", "openai", "qwen"] = "deepseek"
    llm_api_key: str = ""

    # Mock 模式开关：P0-5 已删除核心 mock 分支（chat/job/resumes 三个 service/路由），
    # 但 `app.llm.chains.job_recommender` 仍引用此字段（任务范围外，暂未清理）。
    # 一旦 job_recommender.py 的 mock 分支被移除，应同步删除本字段。
    mock_mode: bool = False
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-v4-flash"
    llm_vision_model: str = "qwen-vl-plus"
    llm_temperature: float = 0.4
    llm_max_tokens: int = 4096
    custom_llm_exempt_quota: bool = True

    subscription_qr_base_url: str = ""

    sentry_dsn: str = ""

    # ============================================================
    # API 限流配置（RateLimitMiddleware）
    #   单位：每 user / window 秒内允许的请求数。快速切换匹配、加载预览等
    #   正常操作会一次性并发多个请求，默认值过低会导致 429 后整页预览与
    #   右侧信息都加载不出来（生产事故）。生产可按需通过 .env 调大。
    # ============================================================
    rate_limit_requests: int = 600
    rate_limit_window_seconds: int = 60

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
