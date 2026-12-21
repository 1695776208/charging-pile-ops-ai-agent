from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.exam_service import exam_service
from app.core.database import get_db
from app.core.security import CurrentUserContext, get_current_user
from app.models.entities import AIExamAssignment, AIExamPaper, Station, User

router = APIRouter(prefix="/exams", tags=["员工知识库技能考核与模拟刷题"])


class GenerateAssignExamRequest(BaseModel):
    title: str = Field(default="")
    category: str = Field(default="全部知识库")
    doc_ids: list[str] = Field(default_factory=list)
    question_count: int = Field(default=5, ge=2, le=8)
    pass_score: int = Field(default=80, ge=50, le=100)
    target_user_ids: list[str] = Field(default_factory=list)


class SubmitExamRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class PracticeExamRequest(BaseModel):
    category: str = Field(default="全部知识库")
    topic: str = Field(default="")
    question_count: int = Field(default=3, ge=2, le=6)


@router.post("/generate-and-assign")
async def generate_and_assign_exam(
    req: GenerateAssignExamRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """管理员基于 RAG 知识库一键出题并下发给一线运维人员。"""
    if current_user.data_scope not in ("platform", "project", "station"):
        raise HTTPException(status_code=403, detail="仅管理员可一键下发员工考核")
    return await exam_service.create_and_assign_exam(
        db,
        title=req.title,
        category=req.category,
        doc_ids=req.doc_ids or None,
        question_count=req.question_count,
        pass_score=req.pass_score,
        target_user_ids=req.target_user_ids or None,
        created_by=current_user.id,
    )


@router.get("/admin/overview")
async def admin_exam_overview(
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """管理员查看全员知识库技能考核大盘、试卷列表与作答详情。"""
    if current_user.data_scope not in ("platform", "project", "station"):
        raise HTTPException(status_code=403, detail="仅管理员可查看全员考核大盘")

    papers = (await db.execute(select(AIExamPaper).order_by(desc(AIExamPaper.created_at)).limit(30))).scalars().all()
    assignments = (
        await db.execute(select(AIExamAssignment).order_by(desc(AIExamAssignment.assigned_at)).limit(300))
    ).scalars().all()
    users = {u.id: u for u in (await db.execute(select(User))).scalars().all()}
    stations = {s.id: s.station_name for s in (await db.execute(select(Station))).scalars().all()}
    paper_map = {p.id: p for p in papers}

    done = [a for a in assignments if a.status == "已完成" and a.score is not None]
    passed = [a for a in done if a.passed]
    weak_counts: dict[str, int] = {}
    for a in done:
        for wt in a.weak_topics or []:
            weak_counts[wt] = weak_counts.get(wt, 0) + 1

    return {
        "kpis": {
            "paper_count": len(papers),
            "total_assigned": len(assignments),
            "completed_count": len(done),
            "pending_count": len(assignments) - len(done),
            "avg_score": round(sum(float(a.score or 0) for a in done) / len(done), 1) if done else None,
            "pass_rate_pct": round(len(passed) / len(done) * 100, 1) if done else None,
            "top_weak_topics": [{"topic": k, "count": v} for k, v in sorted(weak_counts.items(), key=lambda x: x[1], reverse=True)[:5]],
        },
        "papers": [
            {
                "id": p.id,
                "title": p.title,
                "category": p.category,
                "source_doc_titles": p.source_doc_titles or [],
                "question_count": len(p.questions or []),
                "pass_score": p.pass_score,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in papers
        ],
        "assignments": [
            {
                "id": a.id,
                "paper_id": a.paper_id,
                "paper_title": paper_map[a.paper_id].title if a.paper_id in paper_map else "技能考核",
                "pass_score": paper_map[a.paper_id].pass_score if a.paper_id in paper_map else 80,
                "user_id": a.user_id,
                "user_name": users[a.user_id].real_name if a.user_id in users else "运维员",
                "username": users[a.user_id].username if a.user_id in users else "",
                "station_name": stations.get(users[a.user_id].station_id, "片区机动组") if a.user_id in users else "",
                "status": a.status,
                "score": a.score,
                "passed": a.passed,
                "ai_feedback": a.ai_feedback,
                "weak_topics": a.weak_topics or [],
                "grading_detail": a.grading_detail or [],
                "assigned_at": a.assigned_at.isoformat() if a.assigned_at else None,
                "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            }
            for a in assignments
        ],
    }


@router.get("/my")
async def list_my_exams(
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """员工端查询本人待作答与已完成的正式考核试卷（待作答状态隐藏标准答案）。"""
    asgns = (
        await db.execute(
            select(AIExamAssignment)
            .where(AIExamAssignment.user_id == current_user.id)
            .order_by(desc(AIExamAssignment.assigned_at))
        )
    ).scalars().all()
    p_ids = [a.paper_id for a in asgns]
    papers = {}
    if p_ids:
        rows = (await db.execute(select(AIExamPaper).where(AIExamPaper.id.in_(p_ids)))).scalars().all()
        papers = {p.id: p for p in rows}

    items = []
    for a in asgns:
        p = papers.get(a.paper_id)
        if not p:
            continue
        safe_questions = [
            {
                "id": q["id"],
                "q_type": q.get("q_type", "single"),
                "topic": q.get("topic"),
                "source_doc": q.get("source_doc"),
                "question": q.get("question"),
                "options": q.get("options") or [],
                "points": q.get("points", 20),
            }
            for q in (p.questions or [])
        ]
        items.append(
            {
                "id": a.id,
                "paper_id": p.id,
                "title": p.title,
                "category": p.category,
                "source_doc_titles": p.source_doc_titles or [],
                "pass_score": p.pass_score,
                "total_score": p.total_score,
                "question_count": len(safe_questions),
                "questions": safe_questions,
                "status": a.status,
                "score": a.score,
                "passed": a.passed,
                "ai_feedback": a.ai_feedback,
                "weak_topics": a.weak_topics or [],
                "grading_detail": a.grading_detail or [],
                "assigned_at": a.assigned_at.isoformat() if a.assigned_at else None,
                "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            }
        )

    return {
        "pending_count": sum(1 for x in items if x["status"] == "待作答"),
        "completed_count": sum(1 for x in items if x["status"] == "已完成"),
        "items": items,
    }


@router.post("/{assignment_id}/submit")
async def submit_exam(
    assignment_id: str,
    req: SubmitExamRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """员工提交考卷，AI 实时阅卷并输出得分、解析与薄弱知识点。"""
    asgn = (
        await db.execute(
            select(AIExamAssignment).where(
                AIExamAssignment.id == assignment_id,
                AIExamAssignment.user_id == current_user.id,
            )
        )
    ).scalar_one_or_none()
    if not asgn:
        raise HTTPException(status_code=404, detail="考核任务不存在")
    paper = (await db.execute(select(AIExamPaper).where(AIExamPaper.id == asgn.paper_id))).scalar_one_or_none()
    if not paper:
        raise HTTPException(status_code=404, detail="关联试卷不存在")
    return await exam_service.grade_submission(db, assignment=asgn, paper=paper, answers=req.answers)


@router.post("/practice")
async def generate_practice_quiz(
    req: PracticeExamRequest,
    _: CurrentUserContext = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """员工随时发起知识库模拟刷题自测（返回完整解析便于即时学习）。"""
    questions, doc_titles = await exam_service.generate_questions_from_kb(
        db,
        category=req.category,
        question_count=req.question_count,
        include_short_answer=False,
        focus_topic=req.topic,
    )
    return {"questions": questions, "source_doc_titles": doc_titles}
