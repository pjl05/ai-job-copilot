"""JobRecommendationRecord model — V2 module 9 / task 9-5.

Persists the user's latest job recommendation analysis result so
that reopening /job-recommendation can show the cached result
instead of forcing another LLM call.

Design notes:

- **One row per user.** Uniqueness on ``user_id`` is enforced via a
  unique index. This matches the product intent: each user has
  exactly one "current" job recommendation; a re-analysis
  *overwrites* the previous one (PUT-style upsert via the route),
  not appends a history. If we later need history, we'll add a
  sibling ``job_recommendation_history`` table — keeping this
  table single-row keeps the read path trivial.

- The whole ``JobRecommendationResponse`` payload (jobs +
  reasoning_path + summary) is stored as a JSON blob in
  ``result_json``. We re-validate it on read via the same
  ``JobRecommendation`` / ``ReasoningNode`` schemas used by the
  live path, so a corrupted row just returns 404 instead of
  crashing the page.

- ``resume_id`` is denormalized so the route can refuse to save a
  result against a resume the user no longer owns. Kept as FK
  with ON DELETE SET NULL so deleting the resume doesn't wipe
  the user's already-computed result (matches the existing
  ``InterviewGuide`` policy for ``job_matching_id``).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class JobRecommendationRecord(Base):
    __tablename__ = "job_recommendation_records"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)

    user_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,  # one current record per user — see module docstring
        index=True,
    )

    resume_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("resumes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Full JobRecommendationResponse payload, dumped as JSON.
    # Validated back into Pydantic models on the read path so the
    # frontend sees the same shape whether it gets a fresh or a
    # cached result.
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
    resume = relationship("Resume", foreign_keys=[resume_id])