from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm_client import clean_plain_text, llm_gateway
from app.models.entities import AIExamAssignment, AIExamPaper, AIKnowledgeBase, Message, Role, User
from app.rag.engine import rag_engine


# 结合内置知识库核心内容预置的高质量兜底题库（断网/测试模式也能精准出题）
BUILTIN_KB_QUESTION_BANK: list[dict[str, Any]] = [
    {
        "q_type": "single",
        "category": "故障案例库",
        "topic": "功率模块过温降额排查",
        "source_doc": "直流快充桩功率模块过温故障排查与根因案例库",
        "question": "直流快充桩满载输出降功率至 30kW 并报功率模块 82℃ 过温保护时，首要安全与现场排查顺序应为？",
        "options": [
            "A. 直接远程重启继续满载运行观察",
            "B. 先断电挂牌验电，清理进风口防尘滤网与风道积灰，复测风机转速及满载温升（<78℃）",
            "C. 仅擦拭充电桩外壳屏幕后直接恢复送电",
            "D. 调高软件过温保护阈值至 95℃ 屏蔽告警",
        ],
        "answer": "B",
        "explanation": "功率模块过温首要根因多为进风口滤网积灰阻塞导致风量骤降，必须按 SOP 先断电挂牌验电再清灰、查风机转速，并满载复测确认温度稳定在 78℃ 以下。",
        "points": 20,
    },
    {
        "q_type": "single",
        "category": "设备手册",
        "topic": "液冷超充绝缘阻抗偏低(IMD)",
        "source_doc": "液冷超充桩直流母线绝缘阻抗偏低(IMD告警)诊断手册",
        "question": "液冷超充桩在阴雨/低温高湿环境下报直流母线绝缘阻抗偏低（IMD 告警），最关键的定位排查思路是？",
        "options": [
            "A. 分段隔离排查桩侧母线与枪线/车端侧，检查枪头凝露、液冷微渗及 SPD 防雷器是否击穿",
            "B. 无需隔离直接更换全部功率模块",
            "C. 仅重启后台计费单元即可消除",
            "D. 直接短接绝缘监测模块继续充电",
        ],
        "answer": "A",
        "explanation": "IMD 告警必须分段区分桩侧与枪线/车端侧，优先排查潮湿凝露、液冷管路微渗及 SPD 击穿。",
        "points": 20,
    },
    {
        "q_type": "single",
        "category": "设备手册",
        "topic": "BMS握手超时(E204)排查",
        "source_doc": "重卡直流桩BMS握手与CAN通信超时(E204)技术规范",
        "question": "重卡直流桩在充电握手阶段报 BMS 通信超时（E204），以下哪项属于规范要求的核心硬件核查指标？",
        "options": [
            "A. 检查站点监控摄像头清晰度",
            "B. 核查辅助电源 12V/24V 切换、CAN 终端电阻（120Ω）是否虚接及 CC1/CC2 导引电压",
            "C. 只检查灭火器压力表是否在绿区",
            "D. 更换场站地锁电池",
        ],
        "answer": "B",
        "explanation": "E204 典型原因为辅助电源 12V/24V 切换异常、CC1/CC2 导引电压偏移或 CAN 120Ω 终端电阻虚接，协议应满足 GB/T 27930。",
        "points": 20,
    },
    {
        "q_type": "single",
        "category": "SOP知识库",
        "topic": "极端天气特巡与防冻防潮",
        "source_doc": "光储充场站迎峰度冬及极端天气特巡标准作业指导书(SOP)",
        "question": "气温触发 ≤5℃ 寒潮低温预警开展专项特巡时，户外液冷超充站与储能仓的必检重点不包括哪一项？",
        "options": [
            "A. 液冷管路保温与防冻液循环压力状态",
            "B. 户外充电枪头密封圈与防凝露绝缘状态",
            "C. 储能电池仓温差阈值与消防灭火器材有效性",
            "D. 随意关闭温控散热与消防监控联动以节省电量",
        ],
        "answer": "D",
        "explanation": "寒潮特巡严禁关闭温控与消防监控联动，必须重点检查液冷防冻、枪头防潮防凝露、电池仓温差和消防合规。",
        "points": 20,
    },
    {
        "q_type": "single",
        "category": "运维制度",
        "topic": "工单子任务与异常重排硬规则",
        "source_doc": "充电桩运维工单子任务计算与异常重排管理制度",
        "question": "当现场突发异常（如运维员请假）触发工单异常重排时，系统硬规则要求如何处理已执行部分？",
        "options": [
            "A. 清空整张工单全部从头重派",
            "B. 锁定已完成工单、已核查故障与已完成巡检，仅对未完成部分执行局部修复优先重排（单任务最多重排 3 次）",
            "C. 无限次循环重排直至全员空闲",
            "D. 将未完成工单直接改派给平台管理员自行上门",
        ],
        "answer": "B",
        "explanation": "异常重排必须锁定已完成工作避免重复劳动，采用局部修复优先策略，且单任务最大重排次数 ≤ 3 次防止死循环，改派对象只能是一线运维工程师。",
        "points": 20,
    },
    {
        "q_type": "short",
        "category": "故障案例库",
        "topic": "现场过温故障标准处置与验收",
        "source_doc": "直流快充桩功率模块过温故障排查与根因案例库",
        "question": "【情景简答】若你到达张江超充站处理 2# 桩功率模块 82℃ 过温降额故障，请简述从安全准备、核心排查处理到复测留档的 3 个关键步骤。",
        "options": [],
        "answer": "1. 断电挂牌验电确认无电安全作业；2. 清理进风口防尘滤网与风道积灰并检查柜顶散热风机转速/轴承是否卡滞；3. 恢复送电满载复测 30 分钟确认模块温度低于 78℃ 且无告警，拍摄清理前后对比照片上传系统留档闭环。",
        "keywords": ["断电", "验电", "滤网", "风道", "风机", "复测", "78", "拍照", "留档"],
        "explanation": "现场消缺必须遵循「安全断电验电 → 清灰查风机/模块 → 满载复测温升与拍照留档」三步闭环。",
        "points": 20,
    },
]


def _extract_json_array(raw: str) -> Optional[list[dict[str, Any]]]:
    if not raw:
        return None
    m = re.search(r"\[[\s\S]*\]", raw)
    if not m:
        return None
    try:
        parsed = json.loads(m.group(0))
        if isinstance(parsed, list) and parsed:
            return parsed
    except Exception:
        return None
    return None


class ExamService:
    """基于 RAG 知识库的 AI 技能考核出题、一键下发、自动阅卷与模拟刷题引擎。"""

    async def generate_questions_from_kb(
        self,
        db: AsyncSession,
        *,
        category: str = "全部知识库",
        doc_ids: Optional[list[str]] = None,
        question_count: int = 5,
        include_short_answer: bool = True,
        focus_topic: str = "",
    ) -> tuple[list[dict[str, Any]], list[str]]:
        # 严格遵循 RAG V3 治理边界：只基于 active 生效版本出题，严禁拿已归档旧制度或管理员保密底价表给一线员工出题！
        kb_excerpt = ""
        doc_titles: list[str] = []

        if focus_topic and not doc_ids:
            rag_cat = None if (not category or category == "全部知识库") else category
            rag_hits = await rag_engine.search(db, query=focus_topic, category=rag_cat, top_k=4, use_rerank=True)
            # Filter out admin-only confidential docs (must allow ROLE_FIELD_STAFF or open)
            public_doc_ids = {
                d.id
                for d in (await db.execute(select(AIKnowledgeBase).where(AIKnowledgeBase.status == "active"))).scalars().all()
                if not d.allowed_roles or "ROLE_FIELD_STAFF" in d.allowed_roles
            }
            safe_hits = [h for h in rag_hits if h["id"] in public_doc_ids]
            if safe_hits:
                doc_titles = list(dict.fromkeys(h["title"] for h in safe_hits))
                kb_excerpt = "\n\n".join(
                    f"【文档：{h['title']}（{h.get('version', 'v2.0')} · {h.get('section_path', '')}）】\n{h['snippet'][:950]}"
                    for h in safe_hits
                )[:4800]

        if not kb_excerpt:
            stmt = select(AIKnowledgeBase).where(AIKnowledgeBase.status == "active")
            if doc_ids:
                stmt = stmt.where(AIKnowledgeBase.id.in_(doc_ids))
            elif category and category != "全部知识库":
                stmt = stmt.where(AIKnowledgeBase.category == category)
            raw_docs = (await db.execute(stmt.order_by(desc(AIKnowledgeBase.created_at)).limit(20))).scalars().all()
            # 排除仅管理员可见的保密文档（除非管理员显式指定了 doc_ids）
            docs = (
                raw_docs
                if doc_ids
                else [d for d in raw_docs if not d.allowed_roles or "ROLE_FIELD_STAFF" in d.allowed_roles]
            )[:8]
            if not docs:
                all_active = (await db.execute(select(AIKnowledgeBase).where(AIKnowledgeBase.status == "active").limit(12))).scalars().all()
                docs = [d for d in all_active if not d.allowed_roles or "ROLE_FIELD_STAFF" in d.allowed_roles][:6]

            doc_titles = [d.title for d in docs]
            kb_excerpt = "\n\n".join(
                f"【文档：{d.title}（分类：{d.category} · {d.version}）】\n{(d.summary or '')}\n{(d.content_text or '')[:700]}"
                for d in docs
            )[:4800]

        n_total = max(2, min(8, int(question_count)))
        n_short = 1 if (include_short_answer and n_total >= 3) else 0
        n_single = n_total - n_short
        pts_each = round(100 / n_total)

        system_prompt = (
            "你是充电桩运维高级培训考官。请严格基于给定知识库内容出题，不得编造知识库之外的虚假数值。"
            "只输出合法 JSON 数组，不要输出任何额外解释或 markdown 代码块。"
        )
        user_prompt = (
            f"请基于以下知识库文档生成 {n_total} 道一线运维技能考核题"
            f"（其中 {n_single} 道单选题 q_type='single'，{n_short} 道情景简答题 q_type='short'）。"
            + (f"重点侧重主题：{focus_topic}。" if focus_topic else "")
            + "\n每题 JSON 字段必须包含：\n"
            '{"q_type":"single或short","topic":"知识点短标题","source_doc":"出处文档标题","question":"题干",'
            '"options":["A. ...","B. ...","C. ...","D. ..."],"answer":"单选填A/B/C/D，简答填标准要点",'
            '"keywords":["简答题评分关键词3-6个"],"explanation":"简明解析","points":'
            f"{pts_each}"
            "}\n\n知识库原文：\n"
            + kb_excerpt
        )

        llm_res = await llm_gateway.generate(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            fallback_text="",
            agent_name="exam_generator",
            temperature=0.3,
        )

        generated = _extract_json_array(llm_res.get("text", "")) if llm_res.get("mode") == "live_llm" else None
        questions: list[dict[str, Any]] = []

        if generated:
            for idx, item in enumerate(generated[:n_total], start=1):
                q_type = "short" if str(item.get("q_type", "")).lower() == "short" else "single"
                opts = item.get("options") or []
                if q_type == "single" and len(opts) < 2:
                    continue
                ans = str(item.get("answer", "A")).strip()
                if q_type == "single":
                    ans = ans[:1].upper() if ans and ans[:1].upper() in ("A", "B", "C", "D") else "A"
                questions.append(
                    {
                        "id": f"q{idx}",
                        "q_type": q_type,
                        "topic": str(item.get("topic") or "运维知识要点")[:40],
                        "source_doc": str(item.get("source_doc") or (doc_titles[0] if doc_titles else "运维知识库")),
                        "question": clean_plain_text(str(item.get("question") or ""), max_len=260),
                        "options": [clean_plain_text(str(o), max_len=140) for o in opts[:4]] if q_type == "single" else [],
                        "answer": ans,
                        "keywords": [str(k) for k in (item.get("keywords") or [])[:8]],
                        "explanation": clean_plain_text(str(item.get("explanation") or "参见知识库标准 SOP。"), max_len=240),
                        "points": pts_each,
                    }
                )

        # 确定性兜底补齐（保证离线/测试模式 100% 输出完整高质量试卷）
        if len(questions) < n_total:
            pool = [q for q in BUILTIN_KB_QUESTION_BANK if (category == "全部知识库" or q["category"] == category)]
            if len(pool) < n_total:
                pool = list(BUILTIN_KB_QUESTION_BANK)
            singles = [q for q in pool if q["q_type"] == "single"]
            shorts = [q for q in pool if q["q_type"] == "short"]
            picked: list[dict[str, Any]] = []
            picked.extend(singles[:n_single])
            if n_short and shorts:
                picked.extend(shorts[:n_short])
            for q in pool:
                if len(picked) >= n_total:
                    break
                if q not in picked:
                    picked.append(q)

            questions = []
            for idx, q in enumerate(picked[:n_total], start=1):
                questions.append(
                    {
                        "id": f"q{idx}",
                        "q_type": q["q_type"],
                        "topic": q["topic"],
                        "source_doc": q["source_doc"],
                        "question": q["question"],
                        "options": list(q.get("options") or []),
                        "answer": q["answer"],
                        "keywords": list(q.get("keywords") or []),
                        "explanation": q["explanation"],
                        "points": pts_each,
                    }
                )

        # 校准总分为精确 100 分
        if questions:
            diff = 100 - sum(int(q["points"]) for q in questions)
            questions[-1]["points"] = int(questions[-1]["points"]) + diff

        return questions, (doc_titles or list({q["source_doc"] for q in questions}))

    async def create_and_assign_exam(
        self,
        db: AsyncSession,
        *,
        title: str,
        category: str = "全部知识库",
        doc_ids: Optional[list[str]] = None,
        question_count: int = 5,
        pass_score: int = 80,
        target_user_ids: Optional[list[str]] = None,
        created_by: Optional[str] = None,
    ) -> dict[str, Any]:
        questions, doc_titles = await self.generate_questions_from_kb(
            db,
            category=category,
            doc_ids=doc_ids,
            question_count=question_count,
            include_short_answer=True,
        )

        paper = AIExamPaper(
            title=title or f"{category}运维技能专项考核",
            category=category,
            source_doc_titles=doc_titles,
            questions=questions,
            pass_score=pass_score,
            total_score=100,
            created_by=created_by,
        )
        db.add(paper)
        await db.flush()

        # 确定下发对象（默认全部一线运维人员 personal scope）
        if target_user_ids:
            users = (await db.execute(select(User).where(User.id.in_(target_user_ids), User.is_active == True))).scalars().all()  # noqa: E712
        else:
            roles = (await db.execute(select(Role).where(Role.data_scope == "personal"))).scalars().all()
            role_ids = [r.id for r in roles]
            users = (
                await db.execute(select(User).where(User.role_id.in_(role_ids), User.is_active == True))  # noqa: E712
            ).scalars().all()

        assigned_items = []
        for u in users:
            asgn = AIExamAssignment(
                paper_id=paper.id,
                user_id=u.id,
                status="待作答",
            )
            db.add(asgn)
            db.add(
                Message(
                    user_id=u.id,
                    msg_type="考核通知",
                    title=f"新技能考核下发：《{paper.title}》",
                    content=f"平台管理员下发了基于知识库的技能考核（共 {len(questions)} 题，及格线 {pass_score} 分），请进入「我的 → 技能考核」及时作答。",
                    detail_payload={"paper_id": paper.id},
                    is_read=False,
                )
            )
            assigned_items.append({"user_id": u.id, "real_name": u.real_name, "username": u.username})

        await db.commit()
        return {
            "paper_id": paper.id,
            "title": paper.title,
            "category": paper.category,
            "source_doc_titles": paper.source_doc_titles,
            "question_count": len(questions),
            "pass_score": paper.pass_score,
            "assigned_count": len(assigned_items),
            "assigned_users": assigned_items,
            "questions": questions,
        }

    async def grade_submission(
        self,
        db: AsyncSession,
        *,
        assignment: AIExamAssignment,
        paper: AIExamPaper,
        answers: dict[str, str],
    ) -> dict[str, Any]:
        details: list[dict[str, Any]] = []
        weak_topics: list[str] = []
        total_earned = 0.0

        for q in paper.questions or []:
            qid = q["id"]
            pts = float(q.get("points", 20))
            user_ans = str(answers.get(qid, "")).strip()
            q_type = q.get("q_type", "single")

            if q_type == "single":
                std = str(q.get("answer", "")).strip().upper()[:1]
                given = user_ans.upper()[:1]
                is_correct = given == std and bool(std)
                earned = pts if is_correct else 0.0
                comment = "回答正确！" if is_correct else f"正确答案应为 {std}。{q.get('explanation', '')}"
            else:
                # 情景简答题：关键词规则保底 + LLM 语义智能评语
                keywords = [str(k) for k in (q.get("keywords") or []) if str(k).strip()]
                if not user_ans:
                    earned = 0.0
                    is_correct = False
                    comment = f"未作答。参考要点：{q.get('answer', '')}"
                else:
                    hit_kw = [kw for kw in keywords if kw.lower() in user_ans.lower()]
                    ratio = (len(hit_kw) / max(1, min(len(keywords), 4))) if keywords else (0.85 if len(user_ans) >= 15 else 0.45)
                    ratio = min(1.0, max(0.25 if len(user_ans) >= 8 else 0.1, ratio))
                    earned = round(pts * ratio, 1)

                    # 若在线大模型可用，让 AI 考官精准点评并复核分数
                    grade_prompt = (
                        f"题目：{q['question']}\n参考标准答案：{q['answer']}\n员工回答：{user_ans}\n满分：{pts}\n"
                        '请返回合法JSON：{"score":数字(0到满分),"comment":"1-2句中文具体点评，指出答对点和遗漏点"}'
                    )
                    llm_g = await llm_gateway.generate(
                        system_prompt="你是公正专业的充电桩运维考官，按参考要点打分并给出简短中文评语，只返回JSON。",
                        user_prompt=grade_prompt,
                        fallback_text="",
                        agent_name="exam_grader",
                        temperature=0.1,
                    )
                    comment = (
                        f"命中核心要点（{'、'.join(hit_kw)}），思路基本准确。"
                        if hit_kw
                        else f"回答较简略，建议补充关键步骤：{q.get('answer', '')[:100]}"
                    )
                    if llm_g.get("mode") == "live_llm":
                        m = re.search(r"\{[\s\S]*\}", llm_g.get("text", ""))
                        if m:
                            try:
                                parsed = json.loads(m.group(0))
                                sc = float(parsed.get("score", earned))
                                earned = round(max(0.0, min(pts, sc)), 1)
                                if parsed.get("comment"):
                                    comment = clean_plain_text(str(parsed["comment"]), max_len=180)
                            except Exception:
                                pass
                    is_correct = earned >= pts * 0.6

            total_earned += earned
            if not is_correct:
                weak_topics.append(f"{q.get('topic', '运维基础')}（《{q.get('source_doc', '知识库')}》）")

            details.append(
                {
                    "id": qid,
                    "q_type": q_type,
                    "topic": q.get("topic"),
                    "source_doc": q.get("source_doc"),
                    "question": q.get("question"),
                    "options": q.get("options") or [],
                    "user_answer": user_ans,
                    "correct_answer": q.get("answer"),
                    "earned_score": earned,
                    "max_score": pts,
                    "is_correct": is_correct,
                    "comment": comment,
                    "explanation": q.get("explanation", ""),
                }
            )

        final_score = round(min(100.0, total_earned), 1)
        passed = final_score >= float(paper.pass_score or 80)
        feedback = (
            f"恭喜通过本次考核！得分 {final_score} 分（及格线 {paper.pass_score} 分），对知识库 SOP 掌握扎实。"
            if passed
            else f"本次得分 {final_score} 分（及格线 {paper.pass_score} 分），建议重点复习：{'；'.join(weak_topics[:3])}，可在 AI 助手中发起模拟刷题巩固。"
        )

        assignment.answers = answers
        assignment.grading_detail = details
        assignment.score = final_score
        assignment.passed = passed
        assignment.ai_feedback = feedback
        assignment.weak_topics = weak_topics
        assignment.status = "已完成"
        assignment.submitted_at = datetime.utcnow()
        await db.commit()

        return {
            "assignment_id": assignment.id,
            "paper_id": paper.id,
            "title": paper.title,
            "score": final_score,
            "pass_score": paper.pass_score,
            "passed": passed,
            "ai_feedback": feedback,
            "weak_topics": weak_topics,
            "grading_detail": details,
        }


exam_service = ExamService()
