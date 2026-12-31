# 09. 测试报告（单元测试、集成测试与性能压测）

## 1. 测试覆盖范围
1. **RAG V2/V3 专项测试（`backend/tests/test_rag_v2.py`）**：
   - 多格式解析（PDF/Word/Excel/Markdown）、结构感知父子切块、版本隔离（归档防串版）、RBAC 权限预过滤、库外拒答防幻觉；
   - 自适应快慢路由、HTTP 202 单文件与批量并发异步入库状态机（SHA-256 批内/库内幂等去重、有界并发 Worker 池、队列查询）。
2. **持久化 Checkpointer 与数据库游标分页测试（`backend/tests/test_db_and_checkpointer.py`）**：
   - `AsyncSqliteSaver` WAL 落盘检查点跨实例重启恢复 `Command(resume=...)` 校验；
   - 9 组生产级联合索引存在性校验、`GET /api/v1/work-orders` Keyset 游标深分页逐页无重无漏校验。
3. **全链路集成测试（`backend/tests/test_backend_e2e.py`）**：
   - 健康检查 `/health` 与 Prometheus `/metrics` 指标暴露、五类工单子任务确定性公式校验；
   - 账号密码登录、微信授权手机号登录、四级数据权限隔离（`platform >= project >= station >= personal`）；
   - 工单/故障/请假/台账全生命周期与 Excel 模板导出、系统规则热更新与审计日志；
   - LangGraph 工作流中断恢复人工确认 + 异常重排 + WebSocket 进度推送 + 标准 MCP 5 大工具 + 双端多轮 ReAct Copilot + AI 提问洞察看板 + RAG 员工技能考核闭环。
4. **前端构建验证**：
   - `frontend/admin-web`：`vue-tsc --noEmit && vite build` 零错误通过；
   - `frontend/staff-h5`：`vite build` 零错误通过。
5. **性能压测**：
   - **API 并发压测（`backend/tests/benchmark_load.py`）**：单进程 SQLite + TestClient 8 并发 64 请求成功率 **100.0%**，吞吐 **110.9 RPS**，P50 **71.14 ms**，P95 **92.3 ms**；
   - **25 万行数据库联合索引与游标深分页压测（`backend/scripts/benchmark_db_indexes.py`，详见 [`backend/evals/db_index_cursor_benchmark.md`](../backend/evals/db_index_cursor_benchmark.md)）**：10 万工单 + 10 万子任务 + 5 万故障实测，员工端待办 Top 20 耗时由 `6.932 ms` 降至 **`0.006 ms`**（**1155.3x**），全量第 4001 页 Keyset 游标分页耗时 **`0.014 ms`**（较旧方案快 **1009.2x**，同索引比 `OFFSET` 快 **234.1x**）。

## 2. 结论
后端全量自动化测试套件（`test_rag_v2.py`、`test_db_and_checkpointer.py`、`test_backend_e2e.py`）、80 题 RAG 消融评测、25 万行数据库压测及双前端生产打包构建均稳定通过，满足交付与线上部署验收标准。
