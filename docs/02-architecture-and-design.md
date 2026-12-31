# 02. 架构、数据库与接口设计文档

## 1. 分层架构
严格按照五层解耦架构建设并持续演进至 V3：
1. **前端多端层**：管理后台 (`frontend/admin-web`, Vue 3 + TypeScript + Ant Design Vue + ECharts，含知识库 V3 工作台与 AI 提问盲区看板)、员工端 H5 (`frontend/staff-h5`, Vue 3 + Leaflet 高德地图)、微信小程序 (`frontend/miniprogram`)
2. **接入层**：Nginx API 网关（限流 `100r/s burst=200`、WebSocket Upgrade 透传、静态资源与双端分发）
3. **FastAPI 应用层**：异步 REST API + WebSocket + JWT 鉴权 + 4 级数据权限 + 滑动窗口限流 + Prometheus 埋点
4. **LangGraph AI Agent 编排层**：`MaintenanceState` 状态机、13 节点主图 + 7 节点异常重排子图、`interrupt()` 人工确认 + 真持久化 Checkpointer（`AsyncPostgresSaver` / WAL 模式 `AsyncSqliteSaver`）原生 `Command(resume=...)` 跨重启恢复 + 双端多轮 ReAct Copilot（按角色严格隔离工具集）
5. **领域服务与 RAG V3 / MCP 工具层**：工单子任务确定性引擎、确定性多约束加权排班求解器（`solver.py`）、故障核查、Excel 模板导出、多通道通知（飞书群/个人私信卡片）、官方 MCP SDK 5 大工具服务（HTTP JSON-RPC + `stdio`）、RAG V3 引擎（MinerU Cloud v4 / `pdfplumber` 解析 + 父子切块 + 自适应快慢路由 + 并发混合检索/Rerank + HTTP 202 批量并发异步入库 Worker 池）
6. **基础设施层**：PostgreSQL 15+（本地开发与 2C2G 轻量部署自动兼容 SQLite 零配置，核心业务表 9 组联合索引 + Keyset 游标分页）、Redis、RabbitMQ、Celery Worker/Beat、MinIO、Zilliz Cloud / Milvus（`BAAI/bge-m3` + `bge-reranker-v2-m3`，无 Key 自动降级本地内存 BM25）、Prometheus + Grafana

## 2. 数据库设计（35 张表 + 9 组生产联合索引）
- 基准 PostgreSQL 15+ DDL 位于 [`deploy/sql/init.sql`](../deploy/sql/init.sql)
- 全量 SQLAlchemy 2.0 ORM 模型位于 [`backend/app/models/entities.py`](../backend/app/models/entities.py)，并在 `init_db()` 中支持增量平滑建列与建索引
- 覆盖 **35 张数据表**：
  - 核心业务与 AI 表（25 张）：`user`, `role`, `role_permission`, `project`, `station`, `charging_pile`, `work_order`, `work_order_subtask`, `inspection_record`, `inspection_item`, `fault_report`, `fault_verification`, `asset_ledger`, `message`, `notification`, `statistics_daily`, `ai_agent_task`, `ai_agent_trace`, `ai_prompt_template`, `ai_knowledge_base`, `ai_knowledge_ingest_task`, `ai_report`, `ai_exception_event`, `ai_feedback`, `operation_log`
  - 系统管理扩展表（5 张）：`sys_menu`, `sys_dict`, `sys_param`, `sys_attachment`, `scheduled_job`
  - 请假、多轮 Copilot 会话与 RAG 技能考核表（5 张）：`leave_request`, `ai_chat_session`, `ai_chat_message`, `ai_exam_paper`, `ai_exam_assignment`
- **生产联合索引与 Keyset 游标分页**：为 `work_order`、`work_order_subtask`、`fault_report`、`message` 补齐 9 组高频联合索引；`GET /api/v1/work-orders` 支持 `limit` + `cursor` 行值元组 `(created_at, id) < (?, ?)` 深分页。

## 3. 核心接口清单
- 小程序/员工端：`/api/v1/auth/wechat-login`, `/api/v1/user/profile`, `/api/v1/work-orders*`（支持 `limit`+`cursor` 游标分页）, `/api/v1/subtasks*`, `/api/v1/inspections`, `/api/v1/faults*`, `/api/v1/leaves*`, `/api/v1/exams*`, `/api/v1/messages*`, `/api/v1/statistics`
- 管理后台：`/api/v1/admin/roles*`, `/api/v1/admin/users*`, `/api/v1/admin/work-orders*`, `/api/v1/admin/faults*`, `/api/v1/admin/assets*`, `/api/v1/admin/reports/statistics`, `/api/v1/admin/reports/export`, `/api/v1/admin/system/*`
- AI Agent、RAG V3、Copilot 与 MCP：
  - 排班与诊断报告：`/api/v1/ai/schedule/one-click`, `/api/v1/ai/agent/tasks*`, `/api/v1/ai/fault/diagnose`, `/api/v1/ai/report/generate`, `/api/v1/ai/reports/compare`, `/api/v1/ai/risk/check`
  - RAG V3 知识库与批量异步入库：`/api/v1/ai/knowledge*`, `/api/v1/ai/knowledge/upload-async` (HTTP 202), `/api/v1/ai/knowledge/upload-batch-async` (HTTP 202), `/api/v1/ai/knowledge/tasks*`, `/api/v1/ai/knowledge/search`, `/api/v1/ai/knowledge/vector-status`
  - 双端 Copilot 与提问洞察：`/api/v1/ai/copilot/chat`, `/api/v1/ai/copilot/sessions*`, `/api/v1/ai/copilot/feishu-binding`, `/api/v1/ai/copilot/feishu-push`, `/api/v1/ai/copilot/analytics`
  - 标准 MCP：`/mcp`（Streamable HTTP JSON-RPC 2.0）、`/api/v1/ai/mcp/*`
- WebSocket 实时进度：`WS /api/v1/ws/agent/tasks/{task_id}`
