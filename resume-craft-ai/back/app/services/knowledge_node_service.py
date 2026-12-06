"""Knowledge node service.

CRUD for knowledge nodes + the resume→knowledge sync function +
the matching-context builder (cached).

Sync trigger: called from analysis_tasks right after
`analyze_and_store_sections` completes (resume parse + section
decomposition finished). Re-parse wipes & re-inserts.
"""
from __future__ import annotations

import secrets
import string
import time
from collections import defaultdict
from threading import Lock
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.logging import get_logger
from app.models import (
    KnowledgeNode,
    KnowledgeNodeSource,
    Resume,
    SectionFocusPoint,
)
from app.schemas.knowledge_node import (
    KnowledgeNodeCreate,
    KnowledgeNodeRead,
    KnowledgeNodeUpdate,
    ResumeGroup,
)

log = get_logger("knowledge_node")

_ALPHABET = string.ascii_lowercase + string.digits

# 匹配上下文内存缓存：key=user_id → (text, expires_at)
_CONTEXT_CACHE: dict[str, tuple[str, float]] = {}
_CONTEXT_TTL = 60.0  # 秒
_CONTEXT_LOCK = Lock()

# 匹配注入的 category 白名单（个人根基信息）
_MATCHING_CATEGORIES = (
    "advantage",
    "summary",
    "skill",
    "internship",
    "project",
    "award",
)


def _new_id() -> str:
    return "kn_" + "".join(secrets.choice(_ALPHABET) for _ in range(20))


def _resume_display_name(resume: Resume | None) -> str:
    """从 Resume 行推导一个可读名称（无 name 字段，用 file_key 兜底）。"""
    if resume is None:
        return "已删除的简历"
    key = resume.file_key or ""
    # file_key 形如 "resumes/xxx.docx" → 取 basename 去后缀
    base = key.rsplit("/", 1)[-1]
    if "." in base:
        base = base.rsplit(".", 1)[0]
    return base or f"简历 {resume.id[-6:]}"


async def list_nodes_grouped(
    db: AsyncSession, *, user_id: str
) -> dict[str, Any]:
    """查当前用户全部知识节点，返回 by_category + by_resume 双视图。"""
    rows = await db.scalars(
        select(KnowledgeNode)
        .where(KnowledgeNode.user_id == user_id)
        .order_by(KnowledgeNode.category.asc(), KnowledgeNode.created_at.asc())
    )
    nodes = list(rows)

    # by_category
    by_category: dict[str, list[KnowledgeNode]] = defaultdict(list)
    for n in nodes:
        by_category[n.category].append(n)

    # by_resume：按 source_resume_id 聚合（manual 来源归入 None 组不在此展示）
    resume_groups: dict[str, list[KnowledgeNode]] = defaultdict(list)
    for n in nodes:
        if n.source_resume_id:
            resume_groups[n.source_resume_id].append(n)

    by_resume: list[dict] = []
    for resume_id, grp in resume_groups.items():
        # 取简历名（批量查避免 N+1：此处简单逐个查，量小可接受）
        resume = await db.get(Resume, resume_id)
        by_resume.append(
            {
                "resume_id": resume_id,
                "resume_name": _resume_display_name(resume),
                "node_count": len(grp),
                "nodes": grp,
            }
        )

    return {
        "by_category": {
            cat: [KnowledgeNodeRead.model_validate(n) for n in nodes]
            for cat, nodes in by_category.items()
        },
        "by_resume": [
            ResumeGroup(
                resume_id=item["resume_id"],
                resume_name=item["resume_name"],
                node_count=item["node_count"],
                nodes=[KnowledgeNodeRead.model_validate(n) for n in item["nodes"]],
            )
            for item in by_resume
        ],
    }


async def get_node_detail(
    db: AsyncSession, *, node_id: str, user_id: str
) -> KnowledgeNode | None:
    """取单个节点（含归属校验）。focus_points 由调用方按需加载。"""
    node = await db.scalar(
        select(KnowledgeNode).where(
            KnowledgeNode.id == node_id,
            KnowledgeNode.user_id == user_id,
        )
    )
    return node


async def load_focus_points_for_node(
    db: AsyncSession, *, node: KnowledgeNode
) -> list[SectionFocusPoint]:
    """resume 来源节点：通过 source_section_id 关联查 focus_points。"""
    if not node.source_section_id:
        return []
    rows = await db.scalars(
        select(SectionFocusPoint)
        .where(SectionFocusPoint.section_id == node.source_section_id)
        .order_by(SectionFocusPoint.order.asc())
    )
    return list(rows)


async def create_manual_node(
    db: AsyncSession, *, user_id: str, payload: KnowledgeNodeCreate
) -> KnowledgeNode:
    node = KnowledgeNode(
        id=_new_id(),
        user_id=user_id,
        source=KnowledgeNodeSource.MANUAL,
        source_resume_id=None,
        source_section_id=None,
        category=payload.category,
        label=payload.label,
        content=payload.content,
    )
    db.add(node)
    await db.commit()
    await db.refresh(node)
    invalidate_knowledge_cache(user_id)
    return node


async def update_manual_node(
    db: AsyncSession,
    *,
    node_id: str,
    user_id: str,
    payload: KnowledgeNodeUpdate,
) -> KnowledgeNode | None:
    """仅 manual 来源可编辑；resume 来源返回 None（路由层报 403）。"""
    node = await get_node_detail(db, node_id=node_id, user_id=user_id)
    if node is None or node.source != KnowledgeNodeSource.MANUAL:
        return None
    if payload.label is not None:
        node.label = payload.label
    if payload.content is not None:
        node.content = payload.content
    await db.commit()
    await db.refresh(node)
    invalidate_knowledge_cache(user_id)
    return node


async def delete_node(
    db: AsyncSession, *, node_id: str, user_id: str
) -> bool:
    """删除节点（resume 来源也允许删，物理删）。"""
    node = await get_node_detail(db, node_id=node_id, user_id=user_id)
    if node is None:
        return False
    await db.delete(node)
    await db.commit()
    invalidate_knowledge_cache(user_id)
    return True


async def sync_resume_to_knowledge(
    db: AsyncSession, *, resume_id: str
) -> int:
    """把一份简历的 sections 同步到 canonical knowledge entries。

    兼容旧调用名；v2 不再把每个 section 直接当成最终知识，而是通过
    knowledge_entry_service 做唯一条目识别和待处理冲突记录。
    """
    try:
        from app.services.knowledge_entry_service import sync_resume

        inserted = await sync_resume(db, resume_id=resume_id)
        log.info("sync_canonical_knowledge_done", resume_id=resume_id, inserted=inserted)
        return inserted
    except Exception as e:  # noqa: BLE001
        await db.rollback()
        log.exception("sync_knowledge_failed", resume_id=resume_id, error=str(e))
        raise


async def delete_nodes_for_resume(
    db: AsyncSession, *, resume_id: str
) -> int:
    """删除某简历的全部知识节点（简历软删时调用）。"""
    result = await db.execute(
        delete(KnowledgeNode).where(
            KnowledgeNode.source_resume_id == resume_id
        )
    )
    await db.commit()
    # 取 user_id 失效缓存（需先查，但行已删；从 result 无法取 user_id，
    # 简单粗暴：此处不精准失效，依赖 TTL 自然过期，或调用方失效）
    return result.rowcount or 0


async def build_knowledge_context_for_matching(
    db: AsyncSession, *, user_id: str
) -> str:
    """构建喂给岗位匹配 LLM 的"用户根基信息"文本（带 60s 内存缓存）。

    兼容入口：返回不带 [KB-N] 索引前缀的纯文本。新调用方应改用
    ``build_knowledge_context_with_indices`` 以获取带索引的文本 + KB 索引表，
    供前端三层溯源对比 modal 中栏展示「该段引用了哪些 KB 项」。
    """
    text, _items = await build_knowledge_context_with_indices(db, user_id=user_id)
    # 缓存旧入口（无索引版）以避免重复查询；带索引版每次实时查
    now = time.time()
    with _CONTEXT_LOCK:
        _CONTEXT_CACHE[user_id] = (text, now + _CONTEXT_TTL)
    return text


async def build_knowledge_context_with_indices(
    db: AsyncSession, *, user_id: str
) -> tuple[str, list[dict[str, str]]]:
    """构建带 [KB-N] 前缀的知识库文本 + KB 索引表。

    与 ``build_knowledge_context_for_matching`` 的差异：
    - 文本中每个 KB 项前缀 [KB-N]（如 "[KB-1] 项目A：xxx"），LLM 输出每段
      rewrite 时返回 knowledge_sources: ["KB-1", "KB-3"]，便于前端三层溯源
      对比 modal 中栏按段展示「该段引用了哪些 KB 项」。
    - 额外返回 items 索引表（kb_id/label/content/category），存入
      匹配生成 Resume.parsed_json.knowledge_items 供前端查找。

    不走 60s 内存缓存（带索引版每次实时查，避免 KB 写入后索引不同步）。
    如有性能需求可考虑独立缓存。

    Returns:
        (text, items)
        text: 注入 LLM 的文本，如
              "【项目经历】\\n- [KB-1] 项目A：xxx\\n- [KB-2] 项目B：yyy"
        items: [{kb_id: "KB-1", label: "项目A", content: "xxx", category: "project"}]
    """
    # Canonical v2 is now the sole matching source. Pending duplicate
    # candidates are deliberately absent until the user resolves them.
    from app.services.knowledge_entry_service import build_matching_context

    return await build_matching_context(db, user_id=user_id)


def invalidate_knowledge_cache(user_id: str) -> None:
    """写入/删除节点后失效匹配上下文缓存。"""
    with _CONTEXT_LOCK:
        _CONTEXT_CACHE.pop(user_id, None)
