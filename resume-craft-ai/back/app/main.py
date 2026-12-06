"""FastAPI application entrypoint."""
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import admin, auth, health, llm, resumes, job_matchings, job_matching_chat, job_matching_pipeline, job_recommendations, company_job_recommendations, chat, interview_guides, stats, autumn_source, admin_autumn_source, documents, application_packs, application_records, user_profile_sources, guided_resume, knowledge, asr, subscription, feedbacks, resume_templates, admin_resume_templates
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import get_logger, setup_logging
from app.core.demo_middleware import DemoAccountMiddleware
from app.core.llm_middleware import CustomLLMMiddleware
from app.core.quota import QuotaMiddleware
from app.core.rate_limit import RateLimitMiddleware
from app.db.redis import close_redis
from app.db.session import AsyncSessionLocal
from app.db.startup_migrations import apply_startup_migrations
from app.services.resume_service import cleanup_expired_resumes
from app.storage.oss import close_oss_client

# 回收站清理任务配置：每小时检查一次软删除超过 7 天的简历。
RECYCLE_BIN_CLEANUP_INTERVAL_SECONDS = 3600
logger = get_logger(__name__)


def _init_sentry() -> None:
    if not settings.sentry_dsn:
        return
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.redis import RedisIntegration
        from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration

        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            environment=settings.env,
            traces_sample_rate=0.1 if not settings.is_production else 0.05,
            integrations=[FastApiIntegration(), RedisIntegration(), SqlalchemyIntegration()],
            send_default_pii=False,
        )
    except Exception:  # noqa: BLE001
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    _init_sentry()
    await apply_startup_migrations()
    # 2026-08-31: PDF 上传链路依赖 LibreOffice (soffice)；启动期做一次软检查，
    # 缺失时打 warn 而不是抛异常 —— 避免阻塞 docx 上传等无关功能。
    try:
        from app.services.pdf_parser_service import _find_soffice
        path = _find_soffice()
        logger.info("libreoffice_available", path=path)
    except Exception as e:
        logger.warning(
            "libreoffice_missing_pdf_upload_disabled",
            error=str(e)[:200],
        )
    # 启动后台回收站清理任务（每小时扫描一次 7 天前软删除的简历，物理清除）。
    cleanup_task = asyncio.create_task(_recycle_bin_cleanup_loop())
    try:
        yield
    finally:
        # 优雅停止：取消后台任务后再关闭 redis。
        cleanup_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa: BLE001
            logger.warning("recycle_bin_cleanup_task_exit_error: %s", e)
        # 2026-09-01: 释放共享 OSS httpx 客户端连接池（在 redis 之后，避免关闭
        # 顺序异常时仍有未关闭的 keepalive 连接占用端口）。
        await close_oss_client()
        await close_redis()


async def _recycle_bin_cleanup_loop() -> None:
    """后台循环：定期物理清除超过 7 天保留期的软删除简历。"""
    while True:
        try:
            # 启动后立即清理一次，避免过期记录要再等待一个周期才物理删除。
            async with AsyncSessionLocal() as db:
                purged = await cleanup_expired_resumes(db)
                if purged:
                    logger.info("recycle_bin_cleanup_task purged=%s", purged)
        except asyncio.CancelledError:
            logger.info("recycle_bin_cleanup_task cancelled, exiting")
            raise
        except Exception as e:  # noqa: BLE001
            # 单次失败不应终止循环 —— 下个 tick 重试
            logger.warning("recycle_bin_cleanup_task_error: %s", e)
        await asyncio.sleep(RECYCLE_BIN_CLEANUP_INTERVAL_SECONDS)


def create_app() -> FastAPI:
    setup_logging()
    _init_sentry()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        debug=settings.debug,
        lifespan=lifespan,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url="/redoc" if not settings.is_production else None,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    app.include_router(health.router, prefix=settings.api_v1_prefix)
    app.include_router(auth.router, prefix=settings.api_v1_prefix)
    app.include_router(admin.router, prefix=settings.api_v1_prefix)
    # 2026-09-08：用户反馈 / 反馈圈（同时挂载用户端 router 与 admin_router）
    app.include_router(feedbacks.router, prefix=settings.api_v1_prefix)
    app.include_router(feedbacks.admin_router, prefix=settings.api_v1_prefix)
    # Dev-only 测试入口（段落提取等）。生产环境自动 404（由 dev_test._guard_debug 拦截）。
    if settings.debug and not settings.is_production:
        from app.api.v1 import dev_test
        app.include_router(dev_test.router, prefix=settings.api_v1_prefix)
    app.include_router(resumes.router, prefix=settings.api_v1_prefix)
    app.include_router(documents.router, prefix=settings.api_v1_prefix)
    app.include_router(job_matchings.router, prefix=settings.api_v1_prefix)
    # 匹配流水线历史消息只读接口，供结果区恢复分析与卡片记录。
    app.include_router(job_matching_chat.router, prefix=settings.api_v1_prefix)
    # 岗位匹配生成流水线；必须在消息读取 router 后注册，两者共用
    # /job-matchings 前缀但路径不冲突。CHAT_OPEN 仅表示流程完成。
    app.include_router(job_matching_pipeline.router, prefix=settings.api_v1_prefix)
    app.include_router(job_recommendations.router, prefix=settings.api_v1_prefix)
    app.include_router(company_job_recommendations.router, prefix=settings.api_v1_prefix)
    app.include_router(chat.router, prefix=settings.api_v1_prefix)
    app.include_router(interview_guides.router, prefix=settings.api_v1_prefix)
    # 岗位网申包：5 个接口（某匹配列表/最新/重新生成/详情/跨匹配列表）。
    # 必须在 job_matching_pipeline 之后注册（共用 /job-matchings 前缀但路径不冲突）。
    app.include_router(application_packs.router, prefix=settings.api_v1_prefix)
    # 独立投递记录册与纯文本个人记录。
    app.include_router(application_records.router, prefix=settings.api_v1_prefix)
    # 个人源信息（信息墙 + 网申包共享 4 类源）：替代旧 quickfill。
    app.include_router(user_profile_sources.router, prefix=settings.api_v1_prefix)
    # 引导式「从0生成简历」8 步向导：session(免配额) + 6 个 LLM 端点(计配额)。
    # 必须在 resumes 之后注册（共用 /resumes 前缀但路径不冲突）。
    app.include_router(guided_resume.router, prefix=settings.api_v1_prefix)
    app.include_router(resume_templates.router, prefix=settings.api_v1_prefix)
    app.include_router(admin_resume_templates.router, prefix=settings.api_v1_prefix)
    app.include_router(knowledge.router, prefix=settings.api_v1_prefix)
    # 简历分析追问对话的语音输入（Aliyun NLS 一句话识别代理）。
    # 独立路由：/asr 前缀，不与现有 /job-matchings 冲突。
    app.include_router(asr.router, prefix=settings.api_v1_prefix)
    app.include_router(stats.router, prefix=settings.api_v1_prefix)
    app.include_router(autumn_source.router, prefix=settings.api_v1_prefix)
    app.include_router(admin_autumn_source.router, prefix=settings.api_v1_prefix)
    # 2026-08-28：付费订阅工单（submit/status 公开；orders/approve/reject 需 admin）。
    app.include_router(subscription.router, prefix=settings.api_v1_prefix)
    app.include_router(llm.router, prefix=settings.api_v1_prefix)

    app.add_middleware(DemoAccountMiddleware)
    app.add_middleware(QuotaMiddleware)
    # CustomLLMMiddleware 放在 QuotaMiddleware 外层，确保配额检查能感知当前请求的自定义 LLM 覆盖状态
    app.add_middleware(CustomLLMMiddleware)
    app.add_middleware(
        RateLimitMiddleware,
        limit=settings.rate_limit_requests,
        window=settings.rate_limit_window_seconds,
        scope="user",
    )

    @app.get("/", include_in_schema=False)
    async def root() -> JSONResponse:
        return JSONResponse(
            {
                "name": settings.app_name,
                "version": "0.2.0",
                "docs": "/docs",
            }
        )

    return app


app = create_app()
