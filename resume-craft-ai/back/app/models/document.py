"""Document (rendered resume preview) model — v3 方案一.

A ``Document`` row holds the rendered preview artifacts for a resume's
.docx: PNG page images + the text-block coordinates the frontend uses to
build its hover/select overlay.

Relationship to ``resumes``: the existing upload/parse pipeline stays the
source of truth for the file itself. This table only stores the *preview
rendering* produced by the LibreOffice + PyMuPDF pipeline. One resume can
have one current render (looked up by ``resume_id``); re-rendering
overwrites the row.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import (
    JSON,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class DocumentStatus(str, Enum):
    """Lifecycle of a render job.

    RENDERING — pipeline running (LibreOffice + PyMuPDF).
    READY     — PNG pages + coordinates available, frontend can render.
    FAILED    — pipeline errored; ``error_message`` holds the reason.
    """

    RENDERING = "RENDERING"
    READY = "READY"
    FAILED = "FAILED"


class Document(Base):
    """A rendered preview of one resume."""

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    resume_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("resumes.id", ondelete="CASCADE"), index=True
    )

    # OSS keys. ``original_key`` mirrors resumes.file_key (the source .docx);
    # ``modified_key`` is reserved for the edit-backfill phase (方案一 step 2).
    original_key: Mapped[str] = mapped_column(String(512))
    modified_key: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # PNG page OSS keys in page order, e.g. ["documents/{rid}/preview/page_0.png"].
    preview_keys: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    metadata_key: Mapped[str | None] = mapped_column(String(512), nullable=True)

    status: Mapped[DocumentStatus] = mapped_column(
        SAEnum(
            DocumentStatus,
            name="document_status",
            native_enum=True,
            length=20,
            values_callable=lambda x: [member.value for member in x],
        ),
        default=DocumentStatus.RENDERING,
        nullable=False,
        index=True,
    )

    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # PNG pixel dimensions (DPI=200). All pages share the same page size for a
    # typical resume; we store page 0's dimensions as the canonical size.
    page_width: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    page_height: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Cached parsed data so the frontend gets everything in one GET without a
    # second OSS round-trip on every page load. ``paragraphs_json`` is the
    # python-docx paragraph list; ``text_blocks_json`` is the PyMuPDF
    # coordinate-block list (already mapped to paragraph_index).
    paragraphs_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    text_blocks_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # User-drawn selection regions (区域框选方案). Each region binds a
    # rectangle on a page to the paragraph_indices it covers; the frontend
    # overlay renders these and the edit-backfill phase reuses the paragraph
    # binding. Stored as a bare JSON array; NULL until the user boxes regions.
    regions_json: Mapped[list | None] = mapped_column(JSON, nullable=True)

    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
