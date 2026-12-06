"""Resume parse + graph build + section analysis.

Called inline from the API layer (no Celery).
"""
from __future__ import annotations

from app.db.session import AsyncSessionLocal


async def run_resume_parse(resume_id: str) -> dict:
    from sqlalchemy import select

    from app.models import Analysis, Resume, ResumeStatus
    from app.services.resume_service import run_parse as service_run_parse

    async with AsyncSessionLocal() as db:
        resume = await db.scalar(select(Resume).where(Resume.id == resume_id))
        if resume is None:
            return {"status": "skipped", "reason": "resume_not_found"}

        resume = await service_run_parse(db, resume=resume)

        if resume.status == ResumeStatus.PARSED and resume.parsed_json:
            from app.llm.schemas import ResumeStructured

            structured = ResumeStructured.model_validate(resume.parsed_json)
            graph = _build_graph(structured)
            analysis = await db.scalar(select(Analysis).where(Analysis.resume_id == resume.id))
            if analysis is None:
                analysis = Analysis(id=f"a_{resume.id[2:]}", resume_id=resume.id)
                db.add(analysis)
            analysis.graph_json = graph
            analysis.risk_score = _heuristic_risk(structured)
            await db.commit()

            from app.services.resume_section_service import analyze_and_store_sections
            await analyze_and_store_sections(db, resume=resume, use_mock=False)

            # section 分析完成后，写入唯一知识条目或创建重复待处理记录，
            # 供自由卡片知识库展示 + 岗位匹配注入已确认信息。
            from app.services.knowledge_node_service import sync_resume_to_knowledge
            await sync_resume_to_knowledge(db, resume_id=resume.id)

            # 基本资料不再从上传简历猜测并回填。它只由「从 0 生成」流程或
            # 用户在知识库中主动编辑，避免上传简历覆盖用户唯一档案。

            # 2026-08-31: PDF 上传路径走 docx_builder 重建一份模板化 .docx，
            # 写回 resume.converted_key。工作台后续"区域编辑回填"基于这份 docx，
            # 与 docx 上传路径走同一链路。
            if resume.source == "pdf_upload" and not resume.converted_key:
                try:
                    from app.services.pdf_to_docx_service import (
                        rebuild_docx_from_pdf_resume,
                    )

                    await rebuild_docx_from_pdf_resume(db, resume=resume)
                except Exception as exc:
                    # docx 重建失败不阻塞主流程：简历已 PARSED，工作台可继续使用
                    # （仅区域编辑功能受限）。状态保持 PARSED，错误写日志。
                    from app.core.logging import get_logger

                    get_logger("analysis_tasks").exception(
                        "pdf_rebuild_failed",
                        resume_id=resume.id,
                        error_type=type(exc).__name__,
                        error_msg=str(exc)[:300],
                    )
        return {"status": resume.status}


def _build_graph(s) -> dict:
    nodes: list[dict] = []
    edges: list[dict] = []
    center = {"id": "root", "type": "candidate", "label": s.basic_info.name or "候选人"}

    nodes.append(center)
    for skill in s.skills:
        nid = f"tech:{skill.name}"
        nodes.append({"id": nid, "type": "tech", "label": skill.name, "level": skill.level})
        edges.append({"source": "root", "target": nid, "type": "knows"})
    for proj in s.projects:
        pid = f"proj:{proj.name}"
        nodes.append({"id": pid, "type": "project", "label": proj.name})
        edges.append({"source": "root", "target": pid, "type": "did"})
        for tech in proj.tech_stack:
            tid = f"tech:{tech}"
            if not any(n["id"] == tid for n in nodes):
                nodes.append({"id": tid, "type": "tech", "label": tech})
            edges.append({"source": pid, "target": tid, "type": "uses"})
    return {"nodes": nodes, "edges": edges}


def _heuristic_risk(s) -> int:
    score = 0
    if not s.experiences:
        score += 30
    if not s.projects:
        score += 20
    if len(s.skills) < 5:
        score += 15
    if not s.basic_info.email:
        score += 5
    return min(score, 100)
