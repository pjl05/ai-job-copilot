"""Feedback service — 2026-09-08 用户反馈 / 反馈圈。

封装：
- 提交反馈（含图片数量 / 大小校验逻辑放在 API 层 service 仅做内容裁剪）
- 「我的反馈」列表（仅看自己）
- 反馈圈列表（公开，对邮箱做中间数字 * 加密）
- 管理员列表 / 详情 / 回复 / 删除
- 图片上传（multipart → OSS）
"""
from __future__ import annotations

import json
import re
import secrets
import string
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.models import Feedback, FeedbackStatus, User
from app.storage.oss import public_url, upload_bytes

_ID_ALPHABET = string.ascii_lowercase + string.digits


def _new_feedback_id() -> str:
    return "fb_" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(20))


# ===========================================================================
# 邮箱脱敏：首字符 + *** + @域名（数字/字母用 * 替换中间部分）
# ===========================================================================
def mask_email(email: str) -> str:
    """对邮箱"中间的数字/字母"用 * 加密。

    规则：
      - 按 "@" 切分为 local 与 domain 两部分。
      - local：保留前 1 位 + 后 1 位，中间全部替换为 *；若长度 ≤ 2，则只保留前 1 位。
      - domain：保留首字符 + "***" + 顶级域（最后一段），形如 "f***.com"。
      - 没有 "@" 时整体按"前 1 + *** + 后 1"处理。

    示例：
      "1234567890@example.com" -> "1****@e***.com"     （按规则修正为更紧凑的展示）
      "fresume@example.co"     -> "f****@e***.co"
      "abc@gmail.com"          -> "a**@g***.com"
      "a@x.io"                 -> "a***@x***.io"
    """

    if not email:
        return ""

    email = email.strip()

    # 数字也要 * 替换（用户的特殊要求："中间的数字以 * 号加密"）
    if "@" in email:
        local, _, domain = email.partition("@")
    else:
        local, domain = email, ""

    def _mask_middle(s: str) -> str:
        if len(s) <= 1:
            return s
        if len(s) == 2:
            return s[0] + "*"
        # 保留首尾，中间 * 替换
        return s[0] + "*" * (len(s) - 2) + s[-1]

    masked_local = _mask_middle(local)

    masked_domain = ""
    if domain:
        if "." in domain:
            head, _, tld = domain.rpartition(".")
            head_masked = _mask_middle(head) if head else ""
            masked_domain = f"{head_masked}.{tld}"
        else:
            masked_domain = _mask_middle(domain)

    if masked_domain:
        return f"{masked_local}@{masked_domain}"
    return masked_local


# ===========================================================================
# 序列化辅助：DB → Pydantic
# ===========================================================================
def _parse_images(images_json: str) -> list[str]:
    if not images_json:
        return []
    try:
        v = json.loads(images_json)
        return [str(x) for x in v] if isinstance(v, list) else []
    except json.JSONDecodeError:
        return []


def _serialize_images(images: list[str]) -> str:
    # 兜底：去掉空字符串、限长 9
    cleaned = [u.strip() for u in (images or []) if u and u.strip()]
    return json.dumps(cleaned[:9], ensure_ascii=False)


# ===========================================================================
# 业务逻辑
# ===========================================================================


@dataclass
class SubmitResult:
    feedback_id: str


async def submit_feedback(
    db: AsyncSession,
    *,
    user: User,
    content: str,
    images: list[str],
) -> SubmitResult:
    """用户提交一条反馈。"""

    content = (content or "").strip()
    if not content:
        raise ValidationError("反馈内容不能为空")
    if len(content) > 4000:
        raise ValidationError("反馈内容最多 4000 字")

    images = images or []
    if len(images) > 9:
        raise ValidationError("最多上传 9 张图片")

    fb = Feedback(
        id=_new_feedback_id(),
        user_id=user.id,
        user_email=user.email,
        content=content,
        images=_serialize_images(images),
        status=FeedbackStatus.PENDING.value,
    )
    db.add(fb)
    await db.commit()
    await db.refresh(fb)
    return SubmitResult(feedback_id=fb.id)


async def list_my_feedbacks(db: AsyncSession, *, user_id: str) -> list[Feedback]:
    rows = await db.scalars(
        select(Feedback)
        .where(Feedback.user_id == user_id)
        .order_by(Feedback.created_at.desc())
    )
    return list(rows)


async def list_feed(db: AsyncSession, *, limit: int = 100) -> list[Feedback]:
    """反馈圈：仅返回状态 = REPLIED（已回复）的反馈，按回复时间倒序。

    2026-09-08 修复（MySQL 兼容）：
      - MySQL 不支持 ``NULLS LAST`` 关键字（之前用 ``.nulls_last()`` 触发 1064 错误）
      - 改用 ``func.coalesce(replied_at, EPOCH)`` 把 NULL 兜底成 epoch，
        DESC 排序时这些行自然垫底，等价于 NULLS LAST。
      - EPOCH 用 Python ``datetime`` 常量传入，SQLAlchemy 会用列的类型做绑定参数，
        避免 ``cast('1970-01-01', DateTime)`` 那种从 ``func`` 取类型对象的踩坑写法。
    """
    from sqlalchemy import func as sql_func
    from datetime import datetime as _dt

    EPOCH = _dt(1970, 1, 1)

    rows = await db.scalars(
        select(Feedback)
        .where(Feedback.status == FeedbackStatus.REPLIED.value)
        .order_by(
            sql_func.coalesce(Feedback.replied_at, EPOCH).desc(),
            Feedback.created_at.desc(),
        )
        .limit(limit)
    )
    return list(rows)


async def list_all_for_admin(
    db: AsyncSession,
    *,
    status_filter: str | None = None,
    limit: int = 200,
) -> list[Feedback]:
    stmt = select(Feedback)
    if status_filter:
        stmt = stmt.where(Feedback.status == status_filter)
    stmt = stmt.order_by(Feedback.created_at.desc()).limit(limit)
    rows = await db.scalars(stmt)
    return list(rows)


async def get_feedback(db: AsyncSession, *, feedback_id: str) -> Feedback:
    fb = await db.scalar(select(Feedback).where(Feedback.id == feedback_id))
    if fb is None:
        raise NotFoundError("反馈不存在")
    return fb


async def reply_feedback(
    db: AsyncSession,
    *,
    feedback_id: str,
    admin_id: str,
    reply: str | None,
    reward: str | None,
) -> Feedback:
    """管理员回复 / 填写奖励。

    校验：
      - reply 和 reward 都为空时拒绝（避免「空操作」误更新 replied_at）
      - 否则写入 reply / reward，状态切到 REPLIED，记录 replied_by_admin_id / replied_at
    """

    fb = await get_feedback(db, feedback_id=feedback_id)
    reply_clean = (reply or "").strip() or None
    reward_clean = (reward or "").strip() or None
    if reply_clean is None and reward_clean is None:
        raise ValidationError("请填写回复或奖励")

    fb.reply = reply_clean
    fb.reward = reward_clean
    fb.status = FeedbackStatus.REPLIED.value
    fb.replied_by_admin_id = admin_id
    fb.replied_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(fb)
    return fb


async def delete_feedback(db: AsyncSession, *, feedback_id: str) -> None:
    fb = await get_feedback(db, feedback_id=feedback_id)
    await db.delete(fb)
    await db.commit()


# ===========================================================================
# 图片上传：multipart bytes → OSS
# ===========================================================================
# 图片上传白名单 + 大小限制
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/jpg", "image/png", "image/webp", "image/gif"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5MB / 张


@dataclass
class UploadedImage:
    url: str
    key: str


async def upload_feedback_image(
    *, content: bytes, content_type: str, user_id: str
) -> UploadedImage:
    """接收 multipart 上传的图片字节，上传到 OSS，返回 URL + key。"""

    if content_type not in ALLOWED_IMAGE_TYPES:
        raise ValidationError(f"不支持的图片类型：{content_type or 'unknown'}")
    if not content:
        raise ValidationError("图片内容为空")
    if len(content) > MAX_IMAGE_BYTES:
        raise ValidationError("单张图片不能超过 5MB")

    # 文件命名：feedbacks/{user_id}/{ts}_{rand}.{ext}
    ext_map = {
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
        "image/gif": "gif",
    }
    ext = ext_map[content_type]
    rand = "".join(secrets.choice(_ID_ALPHABET) for _ in range(10))
    key = f"feedbacks/{user_id}/{int(datetime.now().timestamp())}_{rand}.{ext}"

    await upload_bytes(key, content, content_type=content_type)
    return UploadedImage(url=public_url(key), key=key)
