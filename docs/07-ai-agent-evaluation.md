# 07. AI Agent 与 RAG V3 评估报告

## 1. 评测方法与可复现资产
平台构建了两套自动化定量评测体系（全部脚本与报告已归档于 `backend/scripts/` 与 `backend/evals/`）：
1. **端到端 Agent 编排与并发评测**：[`backend/tests/benchmark_load.py`](../backend/tests/benchmark_load.py)、[`backend/tests/test_backend_e2e.py`](../backend/tests/test_backend_e2e.py) 与 [`backend/tests/test_db_and_checkpointer.py`](../backend/tests/test_db_and_checkpointer.py)；
2. **RAG V1→V3 五档实网消融评测**：基于 22 份多格式工业知识语料（5 PDF + 3 DOCX + 3 XLSX + 11 MD），使用 [`backend/scripts/eval_rag_ablation.py`](../backend/scripts/eval_rag_ablation.py) 在 50 题标准回归集 + 30 题对抗级 Hard Set（共 80 题，全程冷查询 `use_cache=False`）上对 MinerU Cloud v4 + 父子切块 + BM25 + Zilliz Cloud `BAAI/bge-m3` + `BAAI/bge-reranker-v2-m3` + 自适应快慢路由执行逐层消融。

## 2. RAG V1→V3 80 题五档实网消融汇总
完整明细见 [`backend/evals/rag_ablation_80_report.md`](../backend/evals/rag_ablation_80_report.md)（50 题 V1 vs V2 A/B 报告见 [`backend/evals/rag_eval_report_v1_vs_v2.md`](../backend/evals/rag_eval_report_v1_vs_v2.md)）：

| 实验档位 | Std50 通过率 | Hard30 通过率 | **80 题总通过率** | 80 题 Hit@1 | 80 题 MRR | P50 / P95 (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| V1 旧版（pypdf + 400 字硬切） | 68.0% | 46.7% | **60.0%** | 65.0% | 0.6958 | 5.3 / 5.6 |
| V2a（MinerU + 父子 + 缓存 BM25） | 96.0% | 53.3% | **80.0%** | 86.2% | 0.8729 | 3.4 / 4.2 |
| V2b（+ 并发 Zilliz BGE-M3 + RRF） | 96.0% | 66.7% | **85.0%** | 86.2% | 0.8917 | 279.6 / 388.4 |
| V2c（+ Top-8 收敛 Rerank，无快车道） | 98.0% | 90.0% | **95.0%** | 95.0% | 0.9656 | 460.3 / 652.3 |
| **V3 终版（+ 自适应快车道 + 并发 + 缓存）** | **98.0%** | **90.0%** | **95.0%** | **95.0%** | **0.9656** | **460.6 / 583.2** |

- **自适应快慢路由实测**：精确故障码/备件码命中快车道 `13` 题，**P50 = `4.0 ms`**；慢车道复杂口语/多跳查询 P50 = `467.3 ms`；
- **Hard Set 30 题分维度**：零专业词大白话口语题 **`90.0%`**、跨 2 篇文档多跳题 **`75.0%`**、近邻库外新能源陷阱拒答题 **`100.0%`**、旧版钓鱼防串版干扰题 **`100.0%`**。

## 3. 多 Agent 编排与持久化可靠性指标

| 评估维度 | 实测指标 | 结果 | 达标状态 |
| :--- | :--- | :--- | :---: |
| 根因分析准确率 | 过温告警 / 液冷绝缘 IMD / 重卡 BMS 典型故障集命中率 | **100.0%** (3/3) | ✅ 通过 |
| 故障诊断平均耗时 | RAG 检索 + 根因推理 + SOP 生成端到端延迟（本地确定性模式） | **19.2 ms** | ✅ 通过 |
| 报告结构完整率 | 6 大标准模块（运行概览/充放电/诊断/异常/根因/建议）覆盖率 | **100.0%** (6/6) | ✅ 通过 |
| 运维报告生成耗时 | 多 Agent 编排 + MCP 实时采集 + Jinja2 HTML 渲染落盘 | **41.74 ms** | ✅ 通过 |
| 硬约束遵守率 | 巡视/特巡/消缺/设备检查/其他子任务计算公式与负载上限 | **100.0%** | ✅ 通过 |
| 持久化断点恢复 | LangGraph `AsyncPostgresSaver`/`AsyncSqliteSaver` 跨进程重启 `Command(resume=...)` 幂等下发 | **100.0%** | ✅ 通过 |
| 异常重排安全性 | 已执行任务锁定 + `max_replan_count` 防死循环保护 | **100.0%** | ✅ 通过 |

## 4. 生产可观测性与持续闭环
1. 在 `.env` 中配置主备双模型 `LLM_API_KEY`（DeepSeek）与 `ZHIPU_API_KEY`（智谱 GLM），并开启 `LANGCHAIN_TRACING_V2=true` 对接 LangSmith；
2. 利用管理端「员工 AI 高频提问洞察与知识盲区看板」（`GET /api/v1/ai/copilot/analytics`）与 `ai_feedback` 表持续发现知识库缺口与越权试探，反哺语料沉淀与专项考核。
