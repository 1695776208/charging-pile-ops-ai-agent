# AGENTS.md — 充电桩运维管理 AI Agent 平台开发与协作指南

> 本文件面向 AI 编程助手与新接入账号，用于快速掌握项目架构、真实源码约定、常用命令与避坑红线。完整业务功能演示与部署说明见 [README.md](README.md) 及 `docs/01`~`docs/09`。

---

## 1. 项目概览与端口约定

面向充电桩与光储充一体化电站的全栈 AI 运维调度平台，采用五层解耦架构（`api` → `services` → `agents` → `tools/rag/mcp` → `adapters/core`）。

| 服务 | 目录 | 本地端口 | 入口 / 说明 |
| :--- | :--- | :--- | :--- |
| FastAPI 后端 | `backend/` | `:18000` | `app/main.py`；文档 `/docs`，健康检查 `/health`，指标 `/metrics`，MCP `/mcp` |
| PC 管理总控台 | `frontend/admin-web/` | `:15173` | Vue 3 + TypeScript + Ant Design Vue + ECharts |
| 一线员工端 H5 | `frontend/staff-h5/` | `:15174` | Vue 3 + Leaflet（高德路网/卫星地图） |
| 微信小程序 | `frontend/miniprogram/` | — | 原生微信小程序工程 |

- **预置本地演示账号（统一密码 `Admin@123`）**：PC 管理端 `admin`；员工端 H5 `staff01`~`staff12`。

---

## 2. 核心目录地图

```text
backend/app/
├── main.py                      # FastAPI 入口、路由挂载、静态演示资源与生命周期预热
├── api/v1/                      # REST & WebSocket 路由
│   ├── auth.py / admin.py       # 登录、JWT/RBAC 四级权限、系统与审计
│   ├── ai_agent.py              # AI 排班、故障诊断、双端 Copilot、历史报告对比
│   ├── work_orders.py / faults.py / leaves.py  # 工单闭环、故障核查消缺、请假改派
│   ├── exams.py                 # RAG 知识库智能组卷与 AI 阅卷
│   └── messages_stats.py / integrations.py     # 通知统计、高德/飞书/MCP 集成
├── agents/                      # AI 核心编排与智能体
│   ├── workflow.py              # LangGraph 13 节点主排班图 + 7 节点异常重排子图
│   ├── checkpointer.py          # 真持久化 Checkpointer（AsyncPostgresSaver / WAL AsyncSqliteSaver）
│   ├── multi_agents.py          # 多 Agent 节点实现
│   ├── solver.py                # 确定性多约束过滤与方案生成（见第 4 节校准）
│   ├── copilot_agent.py         # PC 端 & 员工端双端多轮 ReAct Copilot（接入本地 Selective-INT8 ONNX 三级漏斗路由器、SSE 真流式输出 `/api/v1/ai/copilot/chat/stream`、按角色隔离工具、RAG V3 溯源/拒答卡片、6条滑动窗口+滚动摘要上下文压缩）
│   ├── intent_router.py         # 本地 ONNX 轻量意图路由器（L0 规则 → L1 bge-base-zh-v1.5 Selective-INT8 ONNX → L2 门控/RBAC 硬隔离与工具裁剪，零 PyTorch 推理依赖）
│   ├── exam_service.py          # RAG 出题与 AI 语义判分引擎
│   └── llm_client.py            # DeepSeek 主引擎 + 智谱 GLM 备用自动切换（单例连接池复用）
├── mcp_server/                  # 官方 MCP SDK 服务（HTTP JSON-RPC + stdio，5 大工具）
│   ├── server.py / ops_mcp.py   # 储能遥测、分时电价、天气预警、站点健康、高德路径规划
├── rag/                         # RAG V3(2.5)：MinerU云端/pdfplumber解析(parser.py)、结构感知父子切块(chunker.py)、BM25内存快照缓存+asyncio.gather并发+自适应快慢路由+Top-8收敛Rerank(engine.py/reranker.py)、有界并发Worker池与批量异步PDF入库状态机(ingest_tasks.py)
├── scripts/                     # build_kb_corpus.py(22份多格式语料)、ingest_kb_corpus.py、eval_rag_v1_vs_v2.py(50题A/B)、eval_rag_ablation.py(80题V1→V3五档消融)
├── evals/                       # rag_eval_50_cases.json、rag_eval_hard_30_cases.json & rag_ablation_80_report.md/.json
├── models/entities.py           # 35 张核心业务/AI 会话/考核/异步知识入库任务 ORM 模型
├── schemas/domain.py            # Pydantic 入参/出参模型
├── core/                        # config, database, security, seed, cache, storage, ws_manager, observability
├── services/                    # 拆单计算、巡检模板、外部集成、飞书卡片通知、Excel 导出
└── tasks/celery_app.py          # Celery 周期巡检与报告任务

frontend/
├── admin-web/src/               # views/（21 个页面，含 AIInsightsView 盲区看板、KnowledgeView V3 工作台）+ components/AdminCopilotDrawer.vue
├── staff-h5/src/                # components/（CopilotChat, PileMapView, WorkOrdersTab, FaultsTab, MineTab 等）
└── miniprogram/                 # 原生小程序

deploy/                          # docker-compose.yml（全栈）& docker-compose.lite.yml（2C2G 双容器）
docs/                            # 01-requirements ~ 09-test-report 全套设计/运维文档
```

---

## 3. 常用开发、启动与验证命令（Windows PowerShell）

### 一键启停与演示重置
```powershell
# 启动后端(:18000) + Admin(:15173) + H5(:15174)
.\start.ps1                # 不自动弹出浏览器可加 -NoBrowser
.\stop.ps1                 # 停止所有由 start.ps1 拉起的进程
.\重置演示数据.bat          # 停止服务 -> 清空本地 SQLite -> 重启重建 8 站 32 桩 12 师傅初始数据
```

### 单独启动后端 / MCP 服务
```powershell
cd backend
$env:PYTHONPATH = "."
uvicorn app.main:app --host 0.0.0.0 --port 18000 --reload

# 以标准 MCP stdio 方式启动（供 Claude Desktop / Cursor / MCP 客户端直连）
python -m app.mcp_server.server --transport stdio
```

### 自动化测试与前端构建校验
```powershell
# 后端端到端测试 + RAG 2.0/V3 + 持久化 Checkpointer / 游标分页测试（零外网 Key 依赖）
cd backend
$env:PYTHONPATH = "."
pytest tests/test_intent_router.py tests/test_rag_v2.py tests/test_db_and_checkpointer.py tests/test_backend_e2e.py -v

# 知识库 22 份多格式语料生成、入库与 80 题 V1→V3 五档实网消融评测
python scripts/build_kb_corpus.py
python scripts/ingest_kb_corpus.py --sync-vectors
python scripts/eval_rag_ablation.py

# 25 万行数据库联合索引与 Keyset 游标深分页压测
python scripts/benchmark_db_indexes.py

# PC 管理后台类型检查与打包
cd frontend/admin-web
npm run build

# 员工端 H5 打包
cd frontend/staff-h5
npm run build
```

---

## 4. 关键源码事实校准（AI 修改代码前必读）

为了避免被早期文档或注释误导，以下是已核实的真实源码状态：

1. **排班求解器 (`backend/app/agents/solver.py`)**：虽然方案标签含 `ortools-balanced`，但当前源码实际为**确定性多约束过滤 + 贪心加权排序**，并未 `import ortools`。修改排班算法时请直接基于 `solver.py` 现有结构迭代。
2. **LangGraph Checkpointer**：已升级为真持久化 Checkpointer（[checkpointer.py](backend/app/agents/checkpointer.py)）：配置 `POSTGRES_CHECKPOINT_URI` 时启用 `AsyncPostgresSaver`，本地/2C2G SQLite 环境自动启用 WAL 模式落盘 `AsyncSqliteSaver`（`*_checkpoints.db`），支持进程重启后原生 `Command(resume)` 恢复断点（并保留 `AIAgentTask.scored_plans` 二级兜底）。
3. **数据库生产索引与游标深分页**：`work_order`、`work_order_subtask`、`fault_report`、`message` 已补齐 9 个联合索引并在 `init_db()` 自动建索引；`GET /api/v1/work-orders` 支持可选 `limit` + `cursor`（SQL 行值元组比较 `(created_at, id) < (?, ?)` 实现 O(log N) 深分页，25 万行实测见 `backend/evals/db_index_cursor_benchmark.md`）。
4. **零配置本地降级**：无任何外部 API Key 时仍可完整启动：
   - 数据库默认 SQLite（`backend/data/charging_ops.db`），Redis 留空退回本地内存缓存；
   - RAG V3（2.5）：默认 `VECTOR_STORE_BACKEND=local` 时运行内存快照缓存 BM25 + 结构感知父子切块 + 版本/RBAC 隔离 + 拒答；配置 `milvus` + `EMBEDDING_API_KEY`（硅基流动 `BAAI/bge-m3`）自动开启「自适应快慢路由：精确故障/备件码走 4ms 内存 BM25 快车道；复杂口语/多跳走 `asyncio.gather` 并发 BM25 + Milvus Dense → RRF → Top-8/1000字收敛 `BAAI/bge-reranker-v2-m3` 精排 + `0.15` 拒答阈值 → 同文档多样性父块回捞」；大 PDF 单/批量上传支持异步状态机与有界并发 Worker 池接口 `POST /api/v1/ai/knowledge/upload-async`、`POST /api/v1/ai/knowledge/upload-batch-async`（HTTP 202 秒返 + `RAG_INGEST_MAX_CONCURRENCY=4` 并发解析 + 批内/库内 SHA-256 幂等去重 + `GET /api/v1/ai/knowledge/tasks` 实时队列与池状态）；配置 `MINERU_API_TOKEN` 开启 MinerU Cloud v4 解析，未配时自动降级 `pdfplumber` 表格增强解析器；
   - 高德天气/路线按「高德 API → Open-Meteo / OSRM → 离线兜底」三级降级（10 分钟 TTL 缓存）；
   - 邮件通知渠道目前为 `queued_smtp` 桩实现，飞书群 Webhook 与个人私信支持真实推送。
5. **冷启动优化**：`llm_client.py` 采用顶层单例连接池复用与启动预热，改动 LLM 初始化代码时避免每次请求重新实例化客户端。
6. **权限隔离与多轮记忆边界**：`copilot_agent.py` 对 `admin` 与一线 `staff` 严格隔离可调用工具集与数据范围，新增 Copilot 工具时必须同步校验角色与当前用户 ID，严禁越权查询他人数据。多轮记忆已真实落地 **双表持久化 (`AIChatSession`/`AIChatMessage`) + 6 条滑动窗口 (`SLIDING_WINDOW_SIZE=6`) + 滚动摘要上下文压缩 (`memory_summary` / `compressed_msg_count`，LLM 压缩 + 确定性兜底)** 与字符预算截断，前端双端顶部支持实时展示窗口状态与展开压缩摘要。

---

## 5. 协作红线与提交规范

- **严禁读取、打印或提交 `.env`**：所有密钥仅放本机 `.env`；新增环境变量时同步更新 `.env.example`。
- **不要改动或提交运行时/媒体文件**：`logs/`、`.run_pids.json`、`backend/data/*.db*`、`backend/data/uploads/`、`video/`、`配音备用/`（保留用户喜爱的 `zh-CN-YunyangNeural` 云扬纯净参考配音样本）、`*.mp4`。
- **改动后最小验证**：
  - 改 `backend/` → 跑 `pytest tests/test_backend_e2e.py -v`；
  - 改 `frontend/admin-web/` 或 `frontend/staff-h5/` → 跑对应目录 `npm run build`。
- **同步文档**：涉及架构、接口、规则或部署方式的大改动时，同步核对 `README.md` 与 `docs/` 对应章节。
