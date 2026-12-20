# 02. 架构、数据库与接口设计文档

## 1. 分层架构
严格按照技术方案第二章分层建设：
1. **前端层**：管理后台 (`frontend/admin-web`, Vue 3 + Ant Design Vue + ECharts)、员工端 H5 (`frontend/staff-h5`)、微信小程序 (`frontend/miniprogram`)
2. **接入层**：Nginx API 网关（限流 `100r/s burst=200`、WebSocket Upgrade 透传、静态资源与前端分发）
3. **FastAPI 应用层**：异步 REST API + WebSocket + JWT 鉴权 + 4级数据权限 + 滑动窗口限流 + Prometheus 埋点
4. **LangGraph AI Agent 编排层**：`MaintenanceState` 状态机、13 节点主图 + 6 节点异常重排子图、`interrupt()` 人工确认 + `Command(resume=...)` 检查点恢复
5. **领域服务层**：工单子任务确定性引擎、故障核查、Excel 模板导出、多通道通知、外部平台 MCP 工具层、权限过滤 RAG 引擎
6. **基础设施层**：PostgreSQL 15+（本地开发自动兼容 SQLite 零配置）、Redis、RabbitMQ、Celery Worker/Beat、MinIO、Milvus/本地混合向量检索、Prometheus + Grafana

## 2. 数据库设计（29 张表）
- 完整 PostgreSQL 15+ DDL 位于 [`deploy/sql/init.sql`](../deploy/sql/init.sql)
- SQLAlchemy 2.0 ORM 模型位于 [`backend/app/models/entities.py`](../backend/app/models/entities.py)
- 覆盖方案 6.1 全部 24 张核心表（`user`, `role`, `role_permission`, `project`, `station`, `charging_pile`, `work_order`, `work_order_subtask`, `inspection_record`, `inspection_item`, `fault_report`, `fault_verification`, `asset_ledger`, `message`, `notification`, `statistics_daily`, `ai_agent_task`, `ai_agent_trace`, `ai_prompt_template`, `ai_knowledge_base`, `ai_report`, `ai_exception_event`, `ai_feedback`, `operation_log`）及 5 张系统管理扩展表（`sys_menu`, `sys_dict`, `sys_param`, `sys_attachment`, `scheduled_job`）。

## 3. 核心接口清单
- 小程序/员工端（5.1）：`/api/v1/auth/wechat-login`, `/api/v1/user/profile`, `/api/v1/work-orders*`, `/api/v1/subtasks*`, `/api/v1/inspections`, `/api/v1/faults*`, `/api/v1/messages*`, `/api/v1/statistics`
- 管理后台（5.2）：`/api/v1/admin/roles*`, `/api/v1/admin/users*`, `/api/v1/admin/work-orders*`, `/api/v1/admin/faults*`, `/api/v1/admin/assets*`, `/api/v1/admin/reports/statistics`, `/api/v1/admin/reports/export`, `/api/v1/admin/system/*`
- AI Agent & RAG & MCP（5.3–5.5）：`/api/v1/ai/work-order/generate`, `/api/v1/ai/fault/diagnose`, `/api/v1/ai/inspection/report`, `/api/v1/ai/maintenance/suggest`, `/api/v1/ai/report/generate`, `/api/v1/ai/reports/compare`, `/api/v1/ai/assistant/ask`, `/api/v1/ai/risk/check`, `/api/v1/ai/agent/tasks*`, `/api/v1/ai/knowledge*`, `/api/v1/ai/mcp/*`
- WebSocket 实时进度（5.4）：`WS /api/v1/ws/agent/tasks/{task_id}`
