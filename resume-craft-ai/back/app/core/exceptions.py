"""Custom exception types and FastAPI exception handlers."""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


class AppException(Exception):
    status_code: int = 500
    code: str = "internal_error"

    def __init__(self, message: str = "", *, status_code: int | None = None, code: str | None = None):
        super().__init__(message)
        self.message = message or self.__class__.__name__
        if status_code is not None:
            self.status_code = status_code
        if code is not None:
            self.code = code


class NotFoundError(AppException):
    status_code = 404
    code = "not_found"


class ConflictError(AppException):
    status_code = 409
    code = "conflict"


class UnauthorizedError(AppException):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(AppException):
    status_code = 403
    code = "forbidden"


class ValidationError(AppException):
    status_code = 422
    code = "validation_error"


class RateLimitError(AppException):
    status_code = 429
    code = "rate_limited"


class InflightLimitError(AppException):
    """Raised when a user already has too many concurrent LLM calls in flight.

    Backed by a Redis counter (see app.core.concurrency). Maps to HTTP 429
    with ``code=inflight_limit_exceeded`` so the frontend can distinguish it
    from the sliding-window rate limiter.
    """
    status_code = 429
    code = "inflight_limit_exceeded"


class CircuitOpenError(AppException):
    """Raised when the LLM upstream circuit breaker is open.

    After ``FAILURE_THRESHOLD`` consecutive LLM failures the circuit opens
    for ``COOLDOWN_SECONDS`` — during that window all LLM calls are
    short-circuited with HTTP 503 ``code=llm_circuit_open``. See
    ``app.llm.circuit_breaker``.
    """
    status_code = 503
    code = "llm_circuit_open"


class QuotaExceededError(AppException):
    status_code = 402
    code = "quota_exceeded"


class TrialQuotaExceededError(AppException):
    """Raised when a trial-mode user hits a core-feature quota limit
    (resume upload / analysis messages / matching JD / from-scratch generate).

    Maps to HTTP 403 with ``code=trial_quota_exceeded``; the message tells
    the user to contact the admin for more quota.
    """
    status_code = 403
    code = "trial_quota_exceeded"


class FeatureQuotaExceededError(AppException):
    """Raised when a paid-plan user (9/19/99) hits the daily feature quota.

    2026-09-03：付费档每日功能额度（upload 1 / generate 2 / matching 6 /
    analysis 25）。Maps to HTTP 403 with ``code=feature_quota_exceeded``。
    """
    status_code = 403
    code = "feature_quota_exceeded"


class InvalidInviteCodeError(AppException):
    """Raised when a registration is attempted with a missing, unknown,
    already-used, or disabled invite code.

    Mapped to HTTP 422 with `{"code": "invalid_invite_code", "message": ...}`
    by the global AppException handler — do NOT change the `code` attribute,
    the frontend relies on it.
    """
    status_code = 422
    code = "invalid_invite_code"


class JobContentExtractionError(AppException):
    """Raised when a job-posting image cannot be turned into text by
    the OCR pipeline. V2 module 6 / task 6-3 distinguishes two failure
    reasons via the `reason` attribute (the message will be persisted
    to JobMatching.error_message by the calling service):

      - ``"ocr_unavailable"`` — the OCR provider is not configured, the
        call timed out, or the SDK raised. These are infrastructure
        problems, not the user's fault.
      - ``"not_job_posting"`` — the OCR call succeeded but the extracted
        text doesn't look like a job posting (too short, no
        recruitment-related keywords, etc.). The image is likely
        something else (a landscape photo, a screenshot of chat, etc.)

    Note: this exception inherits AppException so it is automatically
    serialised by the global handler, but in 6-3 it is *caught at the
    service layer* and translated into JobMatching.status=FAILED +
    error_message — it should rarely (if ever) reach the HTTP boundary.
    """
    status_code = 422

    def __init__(
        self,
        message: str,
        *,
        reason: str = "ocr_unavailable",
    ) -> None:
        super().__init__(message, code=f"job_extraction_failed:{reason}")
        self.reason = reason


class JobRecommendationValidationError(AppException):
    """Raised when the LLM response for job recommendations is so
    malformed that the route can't recover at all.

    V2 module 9 / task 9-4 — most issues are handled by per-item
    validation in the route (filter out malformed jobs, return the
    rest). Reaching this exception means the LLM returned something
    that can't even be interpreted as ``{"jobs": [...]}``.

    Mapped to HTTP 422 with ``code=recommendation_invalid``.
    """
    status_code = 422
    code = "recommendation_invalid"


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppException)
    async def app_exception_handler(_: Request, exc: AppException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )
