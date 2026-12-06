"""Schemas for Feedback (2026-09-08).

含三类：
- 用户端提交 / 查询
- 用户端「反馈圈」展示（对邮箱做中间数字 * 加密）
- 管理端 CRUD / 回复
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


# ===========================================================================
# 用户端
# ===========================================================================


class FeedbackCreateRequest(BaseModel):
    """用户提交反馈。images 是已经在 /feedbacks/upload-image 上传后返回的 OSS URL 列表。"""

    content: str = Field(min_length=1, max_length=4000, description="反馈正文，1-4000 字符")
    images: list[str] = Field(
        default_factory=list,
        max_length=9,
        description="已上传图片的 OSS URL 列表，最多 9 张",
    )


class FeedbackImageUploadResponse(BaseModel):
    """图片上传成功的响应，仅返回 URL。"""

    url: str
    key: str


class FeedbackRead(BaseModel):
    """单条反馈详情（自己的反馈查看时使用，邮箱明文）。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    user_email: str
    content: str
    images: list[str]
    status: str
    reply: str | None = None
    reward: str | None = None
    created_at: datetime
    replied_at: datetime | None = None


class FeedbackFeedItem(BaseModel):
    """反馈圈列表项：对邮箱做中间数字 * 加密。"""

    id: str
    # 加密后的邮箱（首字符 + *** + @域名），由后端在序列化时计算。
    masked_email: str
    content: str
    images: list[str]
    reply: str | None = None
    reward: str | None = None
    created_at: datetime
    replied_at: datetime | None = None


class FeedbackFeedResponse(BaseModel):
    items: list[FeedbackFeedItem]
    total: int


class MyFeedbackItem(BaseModel):
    """「我的反馈」列表项：展示完整状态（包含 PENDING/REPLIED）。"""

    id: str
    content: str
    images: list[str]
    status: str
    reply: str | None = None
    reward: str | None = None
    created_at: datetime
    replied_at: datetime | None = None


class MyFeedbacksResponse(BaseModel):
    items: list[MyFeedbackItem]
    total: int


# ===========================================================================
# 管理端
# ===========================================================================


class AdminFeedbackItem(BaseModel):
    """管理端反馈列表项（明文邮箱 + 回复状态）。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    user_email: str
    content: str
    images: list[str]
    status: str
    reply: str | None = None
    reward: str | None = None
    created_at: datetime
    replied_at: datetime | None = None


class AdminFeedbackListResponse(BaseModel):
    items: list[AdminFeedbackItem]
    total: int


class AdminFeedbackReplyRequest(BaseModel):
    """管理员回复反馈（reply 和 reward 都可独立填写）。"""

    reply: str | None = Field(default=None, max_length=4000)
    reward: str | None = Field(default=None, max_length=255)


class AdminFeedbackReplyResponse(BaseModel):
    """回复成功后返回更新后的反馈详情。"""

    id: str
    status: str
    reply: str | None = None
    reward: str | None = None
    replied_at: datetime | None = None
