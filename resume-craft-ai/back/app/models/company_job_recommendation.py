"""CompanyJobRecommendationRecord model.

Persists the user's latest "大厂推荐投递" analysis (LLM-generated via
DeepSeek, ranking the 250+ companies in the static library against
the user's resume + job recommendation).

V2 / company-jobs module: same one-row-per-user invariant as
``JobRecommendationRecord`` (PUT-style upsert, not history).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CompanyJobRecommendationRecord(Base):
    __tablename__ = "company_job_recommendation_records"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)

    user_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    resume_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    job_recommendation_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("job_recommendation_records.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Fingerprint used to invalidate stale cache when the user's
    # resume or job-recommendation changes. Format:
    #   "resume:{id}@created_at|rec:{version}"
    # Frontend sends its last-known fingerprint on POST; if it matches
    # the server's, we return the cached record without re-running LLM.
    fingerprint: Mapped[str] = mapped_column(String(256), nullable=False, default="")

    # Full payload (profile_summary + algorithm_steps + companies[]).
    result_json: Mapped[dict] = mapped_column(JSON, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user = relationship("User", foreign_keys=[user_id])
