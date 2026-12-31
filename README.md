# 充电桩运维管理 AI Agent 平台

面向充电桩与光储充一体化电站场景的全栈企业级 AI 运维调度平台。系统采用基于 **LangChain / LangGraph** 编排的**五层解耦架构**（接口层 / 服务层 / Agent 编排层 / 工具与 RAG·MCP 层 / 适配层），打通 **PC 管理总控台（Vue 3 + TypeScript + Ant Design Vue + ECharts）**、**一线运维员工端 H5（Vue 3 + Leaflet 高德地图）** 与 **微信小程序** 多端实时联动。

平台核心打造五大企业级 AI 与工程能力闭环：
1. **企业级 RAG V3（2.5）知识库引擎**：MinerU Cloud v4 / `pdfplumber` 复杂表格解析 + 结构感知父子切块 + 自适应快慢路由（精确码 `4ms` 内存 BM25 快车道 / 复杂语义并发混合检索 + `BAAI/bge-reranker-v2-m3` Top-8 收敛精排 + 拒答防幻觉）+ 版本/RBAC 严格隔离 + **HTTP 202 批量并发异步入库 Worker 池**（80 题实网五档消融总通过率 **`95.0%`**）；
2. **标准 MCP 实时感知 + LangGraph 真持久化排班状态机**：13 节点主排班图 + 7 节点异常重排子图，生产级 **`AsyncPostgresSaver` / WAL 模式 `AsyncSqliteSaver`** 持久化 Checkpointer 支持进程重启断点恢复；
3. **双端多轮 ReAct 全能 AI Copilot + 提问洞察与知识盲区看板**：个人业绩查询 / 高德多单路线规划 / 个人飞书定制汇报卡片 / 对话内嵌刷题 / RAG V3 引用溯源与安全拒答门禁，后台实时聚合高频提问与知识盲区；
4. **RAG 知识库 AI 员工技能考核闭环**：管理员一键组卷下发 + 员工端正式考核/独立模拟刷题 + AI 考官秒级判分与 SOP 解析 + 成绩大盘回传；
5. **25 万行级数据库生产索引与 Keyset 游标深分页**：核心表 9 组联合索引 + SQL 行值元组游标分页，10 万工单第 4001 页实测 **`0.014 ms`**（提速 **1009x**）。

---

## 🚀 本次核心升级亮点（V3 生产工程化版本）

### 1. 企业级 RAG V3（2.5）引擎与 80 题五档实网消融

全面重构知识库解析、切块、检索、精排与入库管线（`backend/app/rag/`）：

- **多模态复杂文档解析（`parser.py`）**：配置 `MINERU_API_TOKEN` 时自动调用 **MinerU Cloud v4** 解析多页复杂表格 PDF（带 SHA-256 本地缓存 `backend/data/mineru_cache/`），未配置时零痛降级为 `pdfplumber` 表格还原；Word（`python-docx`）与 Excel（`openpyxl`）均完整还原为结构化 Markdown 表格。
- **结构感知父子切块（`chunker.py`）**：细粒度子块（Child）负责高精度向量与关键词召回，完整上下文父块（Parent）回捞避免表格与长 SOP 截断；支持同文档多样性回捞。
- **自适应快慢双车道 + 并发混合检索 + 收敛精排（`engine.py` / `reranker.py`）**：
  - **快车道（`4.0 ms` P50）**：精确故障码（如 `DC-E104`）、备件编码、国标号直走内存快照缓存 BM25；
  - **慢车道**：复杂口语/多跳问题走 `asyncio.gather` 并发 BM25 + Zilliz Cloud / Milvus（`BAAI/bge-m3` 1024 维）→ RRF 融合 → Top-8 / 1000 字收敛 `BAAI/bge-reranker-v2-m3` 精排 → `0.15` 阈值拒答防幻觉；
  - **企业级治理**：自动过滤 `archived` 历史版本防串版，按 RBAC 角色严格拦截一线员工越权检索管理层保密文档。
- **HTTP 202 批量并发异步入库状态机（`ingest_tasks.py`）**：新增 `POST /api/v1/ai/knowledge/upload-async` 与 `POST /api/v1/ai/knowledge/upload-batch-async`（单次最多 20 份），批内 & 库内 SHA-256 幂等去重 + 有界信号量并发池（`RAG_INGEST_MAX_CONCURRENCY=4`）+ 实时流水线状态追踪（`queued → parsing → chunking → indexing → active | deduplicated | failed`），彻底解决大 PDF 解析 504 网关超时。
- **80 题实网五档消融实测**（50 题标准回归 + 30 题地狱级 Hard Set，全程冷查询 `use_cache=False`，完整报告见 [rag_ablation_80_report.md](backend/evals/rag_ablation_80_report.md)）：

| 实验档位 | Std50 通过率 | Hard30 通过率 | **80 题总通过率** | Hit@1 | MRR | P50 / P95 (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| V1 旧版（pypdf + 400 字硬切） | 68.0% | 46.7% | **60.0%** | 65.0% | 0.6958 | 5.3 / 5.6 |
| V2a（MinerU + 父子 + 缓存 BM25） | 96.0% | 53.3% | **80.0%** | 86.2% | 0.8729 | 3.4 / 4.2 |
| V2b（+ 并发 Zilliz BGE-M3 + RRF） | 96.0% | 66.7% | **85.0%** | 86.2% | 0.8917 | 279.6 / 388.4 |
| V2c（+ Top-8 收敛 Rerank） | 98.0% | 90.0% | **95.0%** | 95.0% | 0.9656 | 460.3 / 652.3 |
| **V3 终版（+ 自适应快车道 + 并发 + 缓存）** | **98.0%** | **90.0%** | **95.0%** | **95.0%** | **0.9656** | **460.6 / 583.2**（快车道 **4.0 ms**） |

> 其中 Hard Set 库外近邻陷阱拒答率 **100.0%**、旧版钓鱼防串版通过率 **100.0%**、零专业词大白话口语题通过率 **90.0%**。

### 2. LangGraph 真持久化 Checkpointer（进程重启断点可恢复）

- 新增 [`backend/app/agents/checkpointer.py`](backend/app/agents/checkpointer.py)，替换纯内存 `MemorySaver`：
  - 配置 `POSTGRES_CHECKPOINT_URI` 时自动启用 **`AsyncPostgresSaver`**；
  - 本地开发 / 2C2G 轻量部署自动启用 WAL 模式落盘 **`AsyncSqliteSaver`**（`*_checkpoints.db`）；
- 排班主图在 `interrupt()` 人工确认挂起后，即使后端进程重启也可原生 `Command(resume=...)` 无缝恢复状态并幂等派单（同时保留 `AIAgentTask.scored_plans` 二级兜底）。

### 3. 数据库生产联合索引 + Keyset 游标深分页（25 万行实测）

- 为 `work_order`、`work_order_subtask`、`fault_report`、`message` 补齐 **9 组生产联合索引**（`init_db()` 增量平滑自动建索引）；
- `GET /api/v1/work-orders` 新增可选 `limit` + `cursor` 游标分页，采用 SQL 行值元组比较 `(created_at, id) < (?, ?)` 消除深分页 `OFFSET` 全扫描退化；
- **25 万行隔离压测实测**（10 万工单 + 10 万子任务 + 5 万故障，完整报告见 [db_index_cursor_benchmark.md](backend/evals/db_index_cursor_benchmark.md)）：

| 业务查询场景 | 优化前中位耗时 | 优化后中位耗时 | 加速倍数 |
| :--- | :---: | :---: | :---: |
| 项目 + 状态筛选最新 20 条工单 | 10.666 ms | **0.016 ms** | **666.6x** |
| 员工端 H5「我的待办工单」Top 20 | 6.932 ms | **0.006 ms** | **1155.3x** |
| 单人单日工单负荷统计（排班覆盖索引） | 4.820 ms | **0.005 ms** | **964.0x** |
| 全量 10 万工单第 4001 页 Keyset 游标分页 | 14.129 ms（旧 OFFSET 84.3 ms） | **0.014 ms** | **1009.2x**（同索引比 OFFSET 快 **234.1x**） |

### 4. 管理端洞察升级与知识库工作台

- **员工 AI 高频提问洞察与知识盲区看板（`AIInsightsView.vue` + `GET /api/v1/ai/copilot/analytics`）**：实时统计双端 Copilot 提问量、RAG 命中率、安全拒答/越权拦截次数、工具响应耗时、提问主题分布与高频知识盲区排行，支持一键跳转补文档或下发专项考核。
- **知识库管理台 V3（`KnowledgeView.vue`）**：内置 RAG V3 交互式检索工作台（支持自适应快车道与 Rerank 开关对比、延迟与得分透视）、批量并发异步上传弹窗与多 Worker 实时流水线抽屉。
- **双端 Copilot RAG V3 卡片**：新增 `kb_citations` 知识溯源引用卡片与 `kb_refusal` 安全拒答门禁卡片；员工端 H5「我的技能考核」新增独立模拟刷题与断点续答。

---

## 🌟 核心业务与 AI 能力全景

### 🤖 1. 双端多轮 ReAct 全能 AI Copilot（严格 RBAC 工具权限隔离）

在 **员工端 H5** 与 **PC 管理总控台** 均内置持久化多轮会话的 **ReAct Function-Calling 智能体**，直连真实业务数据库、RAG V3 知识库、高德 MCP 与个人飞书通道，并按登录角色严格隔离可调用工具集：

| 终端视角 | 核心交互能力 | 工程亮点 |
| :--- | :--- | :--- |
| **📱 一线员工端 H5 悬浮 Copilot** | **查个人真实业绩**：实时查询本人待办、完工率、在途工单与巡检表现 | 工具级数据边界隔离，仅允许查询当前登录师傅本人数据，杜绝越权 |
| **📱 一线员工端 H5 悬浮 Copilot** | **多单高德最优路线规划**：一键串联当日多个待跑站点，生成公里数、耗时与最优顺路卡片 | 实时调用高德驾车路径规划 MCP，卡片内点击站点直接拉起高德导航 |
| **📱 一线员工端 H5 悬浮 Copilot** | **个人飞书定制工作汇报**：用自然语言指定汇报风格，AI 拉取真实工单生成日报/周报并一键推飞书 | 预绑定个人飞书通道，确认后以飞书交互式消息卡片实时送达 |
| **📱 一线员工端 H5 悬浮 Copilot** | **对话内嵌知识库模拟刷题 & RAG 溯源排障**：工余自测交卷即批改，排障附带文档溯源与越权/库外拒答保护 | 实时渲染交互答题卡片、`kb_citations` 引用卡片与 `kb_refusal` 安全门禁卡片 |
| **💻 PC 管理总控台全局抽屉** | **全局风险排查 & 跨页行动联动**：洞察全平台逾期单、气象风险与团队负荷，支持多轮追问排班方案 | 顶部可展开 **`⚡ 已调用工具`** 透明溯源每次 ReAct/RAG/MCP 调用；行动卡片驱动主页面跨页跳转 |

### 📝 2. RAG 知识库 AI 员工技能考核闭环

- **一键 RAG 智能组卷下发**：管理员选择运维手册/SOP 文档、题型与难度，AI 结合知识库原文生成**单选 + 情景简答**专业试卷并批量派发全员。
- **员工端 H5 正式答题 & 独立模拟刷题**：支持正式考核与随时独立自测，交卷由大模型结合知识库标准答案自动完成**客观题判分、简答题语义评分评语与逐题 SOP 解析**。
- **后台成绩大盘实时闭环**：全员交卷进度、平均分、及格率与单人答卷详情实时回传管理后台。

### 🎬 完整功能演示说明

> 为保持 Git 仓库轻量，本地高清演示视频（`*.mp4`、`video/`、`voice_clone/`）已通过 `.gitignore` 排除在代码仓库之外；本地启动平台后可按下方章节复现全链路闭环：
> 1. 五层解耦架构、高德实时气象预警与官方 MCP SDK 5 大工具
> 2. 企业级规则热更新、四级 RBAC 权限与 8 站 32 桩数字台账
> 3. LangGraph 真持久化 AI 智能排班（多方案比选 + 人工确认断点恢复）→ 员工端 H5 GPS 打卡/拍照完工
> 4. RAG V3 故障诊断转消缺、批量并发异步 PDF 入库与 80 题消融检索工作台
> 5. 双端多轮 ReAct Copilot（业绩/高德多单路线/个人飞书汇报卡片/对话刷题/工具溯源）与员工 AI 提问洞察盲区看板
> 6. RAG 知识库 AI 员工技能考核全链路与运营报告多周期对比播报

---

## 🏗️ 五层解耦架构与技术栈

```text
api/        → FastAPI 异步接口 · WebSocket 实时推送 · 参数校验 · JWT / RBAC 四级鉴权
services/   → 工单确定性拆单 · 故障核查转消缺 · 请假改派 · 多通道通知 · Excel 导出
agents/     → LangChain + LangGraph 13+7 节点编排 · 真持久化 Checkpointer · 确定性多约束加权求解 · ReAct Copilot
rag & mcp/  → RAG V3（MinerU/pdfplumber + 父子切块 + 自适应快慢路由 + BGE-M3/Rerank + 批量异步 Worker 池）· 官方 MCP SDK 5 大工具
adapters/   → PostgreSQL 15+ / SQLite（9 组联合索引 + 游标分页）· Redis · Zilliz/Milvus · DeepSeek & 智谱 GLM · 飞书/高德
```

| 层级 | 核心技术选型 |
| :--- | :--- |
| **前端多端** | PC 管理后台：Vue 3 + TypeScript + Ant Design Vue + ECharts；员工端 H5：Vue 3 + Leaflet（高德地图）；原生微信小程序 |
| **后端服务** | Python + FastAPI + WebSocket + Celery + Prometheus + Grafana |
| **AI Agent 引擎** | LangGraph 状态机（`AsyncPostgresSaver` / `AsyncSqliteSaver` 真持久化）+ 确定性多约束加权排班求解器（`solver.py`）+ RAG V3 + 标准 MCP + LangSmith 追踪 |
| **大模型双引擎** | 主引擎 **DeepSeek** + 备用自动故障切换 **智谱 GLM**（单例连接池复用与启动预热） |
| **检索与文档解析** | **SiliconFlow `BAAI/bge-m3`** + **Zilliz Cloud / Milvus** + **`BAAI/bge-reranker-v2-m3`** + **MinerU Cloud v4**（零外网 Key 时自动降级本地内存 BM25 + `pdfplumber`） |
| **存储与部署** | PostgreSQL 15+ / SQLite（零配置本地启动）+ Redis + Docker Compose（含 2C2G 双容器精简方案）+ K8s 清单 |

---

## 🔌 标准 MCP（Model Context Protocol）工具服务

基于官方 Python `mcp` SDK（`MCPServer`）搭建，同时支持 **Streamable HTTP JSON-RPC 2.0（`POST /mcp`）** 与 **独立 `stdio` 进程传输（`python -m app.mcp_server.server --transport stdio`）**，可直接挂载至 Cursor、Claude Desktop 等标准 MCP 客户端：

| MCP 工具名 | 业务能力 | 数据来源与降级策略 |
| :--- | :--- | :--- |
| `get_energy_storage_realtime` | 电站实时功率、负荷率、SOC/SOH、温度与告警 | 支持 `ENERGY_PLATFORM_API_URL` 真实接入；无物理桩体时自动切换数据库联动遥测仿真（标注 `telemetry_simulator`） |
| `get_power_market_tariff` | 多省市分时电价、当前北京时间所处尖峰/峰/平/谷及套利策略 | 上海 / 广东 / 浙江工商业分时电价表 + 实时小时动态计算 |
| `get_weather_advisory` | 区域实时天气与高温/寒潮/暴雨特巡预警 | 优先 **高德实时天气 API** → 自动降级免费 **Open-Meteo** → 离线兜底（10 分钟 TTL 缓存） |
| `get_station_equipment_health` | 站点充电桩在线率、故障数与逾期消缺工单统计 | 实时查询业务数据库（`database_live`） |
| `plan_station_route` | 真实驾车公里数、路况预计耗时、红绿灯数与一键导航链接 | 优先 **高德驾车路径规划 API v3** → 自动降级免费 **OSRM** → Haversine 兜底（10 分钟 TTL 缓存） |

**Cursor / Claude Desktop 原生挂载示例（`mcpServers`）：**

```json
{
  "mcpServers": {
    "charging-ops-platform": {
      "command": "python",
      "args": ["-m", "app.mcp_server.server", "--transport", "stdio"],
      "cwd": "/path/to/repo/backend"
    }
  }
}
```

---

## 📁 目录结构

```text
├── backend/                       # FastAPI + LangGraph + RAG V3 + MCP + Celery 后端服务
│   ├── app/
│   │   ├── api/v1/                # REST & WebSocket 接口（含批量异步入库、游标分页、Copilot 洞察分析）
│   │   ├── agents/                # LangGraph 状态机、真持久化 checkpointer.py、多约束求解器、双端 ReAct Copilot、RAG 考核引擎
│   │   ├── core/                  # 配置、异步数据库与生产联合索引迁移、JWT/RBAC 四级权限、缓存限流、种子数据
│   │   ├── mcp_server/            # 官方 MCP SDK 标准工具服务（stdio + HTTP JSON-RPC 2.0，5 大工具）
│   │   ├── models/                # 35 张核心业务、多轮 AI 会话、技能考核与异步知识入库 ORM 模型
│   │   ├── rag/                   # RAG V3：parser.py / chunker.py / reranker.py / engine.py / ingest_tasks.py / vector_store.py
│   │   ├── services/              # 工单拆单、故障核查、请假改派、Excel 导出、个人/群聊飞书卡片推送
│   │   └── tasks/                 # 定时巡检提醒与周期报告任务
│   ├── data/
│   │   ├── kb_corpus/             # 22 份多格式工业知识语料（5 PDF + 3 DOCX + 3 XLSX + 11 MD）与清单
│   │   └── mineru_cache/          # 5 份 PDF 的 MinerU Cloud v4 解析缓存（便于零 Token 离线复现）
│   ├── evals/                     # 80 题 RAG 五档消融报告、50 题 A/B 报告与 25 万行数据库索引压测报告
│   ├── scripts/                   # 语料生成、入库、RAG 消融评测与数据库 25 万行压测脚本
│   └── tests/                     # 端到端测试、RAG V2/V3 专项测试、持久化 Checkpointer 与游标分页测试
├── frontend/
│   ├── admin-web/                 # PC 管理总控台（:15173，含知识库 V3 工作台、AI 提问盲区看板、全局悬浮 Copilot）
│   ├── staff-h5/                  # 一线运维员手机端 H5（:15174，含高德地图、AI Copilot、正式考核与独立模拟刷题）
│   └── miniprogram/               # 原生微信小程序工程
├── deploy/                        # 生产全栈 docker-compose.yml、2C2G 两容器精简 docker-compose.lite.yml 与 K8s 清单
├── docs/                          # 01-requirements ~ 09-test-report 全套设计、评测与运维文档
├── .env.example                   # 环境变量模板（含 DeepSeek / 智谱 / SiliconFlow / Zilliz / MinerU / 高德 / 飞书配置项）
├── AGENTS.md / CLAUDE.md          # AI 编程助手协作与项目架构速查指南
├── 一键启动.bat / 一键停止.bat     # Windows 本地一键启动与停止脚本
└── 重置演示数据.bat                # 一键恢复至完整演示初始状态（8 站 32 桩 12 师傅）
```

---

## 🚀 快速启动

### 方式一：Windows 一键启动（推荐本地体验）

1. 复制环境变量模板并按需填入你的 API Key（不填也能以内置零配置本地模式正常启动）：
   ```powershell
   Copy-Item .env.example .env
   ```
2. 双击项目根目录的 **[一键启动.bat](./一键启动.bat)**（或运行 `.\start.ps1`）：
   - 自动启动 **FastAPI 后端 (`:18000`)**、**PC 管理后台 (`:15173`)**、**员工端 H5 (`:15174`)**；
   - 默认零配置 SQLite 并自动灌入 8 座场站、32 台充电桩、12 名一线运维师傅与演示工单数据；
   - 关闭服务时双击 **[一键停止.bat](./一键停止.bat)** 即可一键清理进程。

### 方式二：分服务手动启动

```powershell
# 1. 启动后端 (http://127.0.0.1:18000/docs)
cd backend
$env:PYTHONPATH = "."
uvicorn app.main:app --host 0.0.0.0 --port 18000 --reload

# 2. 启动 PC 管理后台 (http://localhost:15173)
cd frontend/admin-web
npm install
npm run dev

# 3. 启动一线员工端 H5 (http://localhost:15174)
cd frontend/staff-h5
npm install
npm run dev
```

### 方式三：生产容器全栈部署 & 2C2G 轻量一键部署

```bash
# 全栈生产部署 (PostgreSQL + Redis + RabbitMQ + Milvus + MinIO + Prometheus + Grafana)
cp .env.example .env
docker compose -f deploy/docker-compose.yml up -d --build

# 2 核 2G 轻量部署（仅 backend + nginx 2 个容器，SQLite + 云端 BGE-M3/Zilliz/MinerU/LLM）
docker compose -f deploy/docker-compose.lite.yml up -d --build
# 管理后台: http://<服务器IP>:18080   员工端 H5: http://<服务器IP>:18081
```

---

## 🧪 自动化测试与基准复现

```powershell
cd backend
$env:PYTHONPATH = "."

# 运行全套后端自动化测试（零外网 Key 依赖）
pytest tests/test_rag_v2.py tests/test_db_and_checkpointer.py tests/test_backend_e2e.py -v

# 复现 25 万行数据库联合索引 & Keyset 游标深分页压测（隔离临时库，零污染业务库）
python scripts/benchmark_db_indexes.py

# 复现 22 份多格式工业知识库构建、入库与 80 题 V1→V3 五档消融评测
python scripts/build_kb_corpus.py
python scripts/ingest_kb_corpus.py --sync-vectors
python scripts/eval_rag_ablation.py
```

---

## 🔐 预置演示账号（统一密码：`Admin@123`）

| 终端 | 账号 | 角色 | 使用场景 |
| :--- | :--- | :--- | :--- |
| **PC 管理后台 (`:15173`)** | `admin` | 平台调度管理员 | 全局大盘、AI 一键排班（真持久化断点恢复）、知识库 V3 工作台与批量异步上传、AI 提问盲区看板、全局悬浮 Copilot、RAG 技能考核出题、故障核查、请假改派与历史报告对比 |
| **员工端 H5 (`:15174`)** | `staff01` | 运维员 · 李明（张江站） | 高德实景桩点地图、接单与 GPS 签到拍照、**AI Copilot（业绩/高德多单路线/个人飞书汇报卡片/对话刷题/RAG 溯源排障）**、正式考核与独立模拟刷题、故障上报与请假 |
| **员工端 H5 (`:15174`)** | `staff04` | 运维员 · 陈刚（虹桥站） | 演示多站并行派单与请假在途工单改派接收 |
| **员工端 H5 (`:15174`)** | `staff02` ~ `staff12` | 华东 / 大湾区运维团队 | 同城智能负载均衡排班与高压电工资质匹配 |
