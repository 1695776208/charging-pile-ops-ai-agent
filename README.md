# 充电桩运维管理 AI Agent 平台

面向充电桩与光储充一体化电站场景的全栈企业级 AI 运维调度平台。系统采用基于 **LangChain / LangGraph** 二次开发的**五层解耦架构**（接口层 / 服务层 / Agent 编排层 / 工具层 / 适配层），打通 **PC 管理总控台（Vue 3 + TypeScript + Ant Design Vue）** 与 **一线运维员工端 H5（Vue 3 + Leaflet 高德地图）** 双端实时联动。

平台核心打造四大企业级 AI 能力闭环：**① 标准 MCP 实时感知与智能预警排班**、**② 双端多轮 ReAct 全能 AI Copilot 助手**（个人业绩查询 / 高德多单路线规划 / 个人飞书定制汇报卡片 / 对话内嵌刷题 / PC 端工具透明溯源与跨页联动）、**③ 基于 RAG 知识库的 AI 员工技能考核闭环**（一键组卷下发 → 手机端答题 → AI 考官秒级阅卷与 SOP 解析 → 后台大盘回传），以及 **④ 故障诊断转消缺、突发请假局部重排与历史报告深度对比**。

---

## 🎬 完整功能演示视频（6 分 29 秒全链路精剪版）

- **成品演示视频**：[充电桩运维AI平台_精剪成品.mp4](./充电桩运维AI平台_精剪成品.mp4)（1080p 高清 · 含定制科技视觉片头与核心能力全景卡、舒缓节奏神经网络解说配音、同步中文字幕、实景飞书弹窗与高德实时联动）
- **演示章节导览**：
  - `00:07` **01 五层解耦架构与标准 MCP**：LangChain/LangGraph 架构全景、高德实时气象 `4.0℃` 预警、官方 MCP SDK 5 大工具 JSON
  - `01:14` **02 企业级规则治理与数字台账**：12 人团队与 3 类 SOP 模板、预警阈值热配置、四级 RBAC 权限与审计日志、8 站 32 桩全景抽屉
  - `02:04` **03 AI 智能排班与多端闭环**：混合约束求解 3 方案比选派单 → 员工端 H5 GPS 打卡/SOP 拍照完工 → 后台实时验收 + 高德实景桩点地图
  - `02:59` **04 突发故障消缺与请假改派**：RAG 故障诊断自动转消缺派单、突发请假自动检出在途工单并一键改派
  - `03:36` **05 双端多轮 ReAct Copilot 深度协同（王牌亮点）**：员工端 H5 个人业绩查询、高德多站驾车路线规划直连导航、个人飞书工作汇报卡片实时弹窗推送、对话内嵌知识库模拟刷题红绿批改；PC 端全局悬浮助手工具调用透明溯源、行动卡片跨页自动跳转与多轮分时段巡检追问
  - `05:07` **06 RAG 知识库 AI 员工技能考核闭环（王牌亮点）**：管理员一键基于知识库出题下发全员 12 人 → 员工端 H5 在线答题 → AI 考官秒级判分、简答评语与标准 SOP 逐题解析 → 成绩实时回传大盘
  - `05:46` **07 运营统计与历史报告深度对比**：多维运营看板、历史周期报告指标对比弹窗切换、AI 报告追问归因与飞书运维群播报

---

## 🌟 核心王牌 AI 功能

### 🤖 1. 双端多轮 ReAct 全能 AI Copilot（严格 RBAC 工具权限隔离）

告别“一问一答就结束”的玩具聊天框！平台在 **员工端 H5** 与 **PC 管理总控台** 均内置持久化多轮会话的 **ReAct Function-Calling 智能体**，直连真实业务数据库、RAG 知识库、高德 MCP 与个人飞书通道，并按登录角色严格隔离可调用工具集：

| 终端视角 | 王牌交互能力 | 核心工程亮点 |
| :--- | :--- | :--- |
| **📱 一线员工端 H5 悬浮 Copilot** | **查个人真实业绩**：对话实时查询本人待办、完工率、在途工单与巡检表现 | 工具级数据边界隔离，仅允许查询当前登录师傅本人数据，杜绝越权 |
| **📱 一线员工端 H5 悬浮 Copilot** | **多单高德最优路线规划**：一键串联当日多个待跑站点，生成公里数、耗时与最优顺路卡片 | 实时调用高德驾车路径规划 MCP，卡片内点击站点直接拉起高德导航 |
| **📱 一线员工端 H5 悬浮 Copilot** | **个人飞书定制工作汇报**：用自然语言指定汇报风格，AI 拉取真实工单生成日报/周报并一键推飞书 | 预绑定个人飞书通道，确认后以飞书交互式消息卡片实时弹窗送达 |
| **📱 一线员工端 H5 悬浮 Copilot** | **对话内嵌知识库模拟刷题**：工余时间随时发起 RAG 自测，在聊天流中直接勾选交卷 | 实时渲染交互答题卡片，交卷即出红绿批改、得分与标准 SOP 错题解析 |
| **💻 PC 管理总控台全局抽屉** | **全局风险排查 & 跨页行动联动**：洞察全平台逾期单、寒潮/高温气象风险与团队负荷，支持多轮追问排班方案 | 顶部可展开 **`⚡ 已调用工具`** 透明溯源每次 ReAct 与 MCP 调用；回复内嵌行动按钮直接驱动主页面跳转 AI 排班/故障大屏 |

### 📝 2. RAG 知识库 AI 员工技能考核闭环

打通“**运维知识沉淀 → 智能出题考核 → 一线实战提能**”全链路，让知识库真正用起来而不是躺在后台吃灰：

- **一键 RAG 智能组卷下发**：管理员在后台选择指定运维手册/SOP 文档、题型与难度，AI 自动结合知识库原文生成**单选 + 情景简答**专业试卷，一键批量派发至全员 12 名一线师傅（自动推送考核通知）。
- **员工端 H5 在线作答 + AI 考官秒级阅卷**：一线师傅在手机端进入「我的知识库技能考核」完成作答，交卷瞬间由大模型结合知识库标准答案自动完成**客观题判分、简答题语义评分与专业评语、逐题 SOP 错题解析**。
- **后台成绩大盘实时闭环**：全员交卷进度、平均分、及格率与单人答卷详情实时回传管理后台，管理者一眼定位团队薄弱环节。

---

## 🏗️ 五层解耦架构与技术栈

```text
api/        → FastAPI 异步接口 · WebSocket 实时推送 · 参数校验 · JWT / RBAC 鉴权
services/   → 工单确定性拆单 · 故障核查转消缺 · 请假改派 · 多通道通知 · 业务闭环
agents/     → LangChain + LangGraph 有状态编排 · CP-SAT/MILP 混合约束求解 · 人工确认中断恢复
tools/      → 多格式 RAG 知识库检索（PDF/Word/Excel/图） · MCP 气象/负荷/设备工具集
adapters/   → 关系型数据库（PostgreSQL / SQLite）· Redis · Milvus · DeepSeek & 智谱 GLM · 飞书机器人
```

| 层级 | 核心技术选型 |
| :--- | :--- |
| **前端双端** | PC 管理后台：Vue 3 + TypeScript + Ant Design Vue + ECharts；员工端 H5：Vue 3 + Leaflet（高德路网/卫星地图）；微信小程序原生工程 |
| **后端服务** | Python + FastAPI + WebSocket + Celery + Prometheus + Grafana |
| **AI Agent 引擎** | LangChain / LangGraph 二次开发多 Agent 编排 + OR-Tools 混合求解器 + 权限过滤混合 RAG + MCP 工具层 + LangSmith 追踪 |
| **大模型双引擎** | 主引擎 **DeepSeek** + 备用自动故障切换 **智谱 GLM**（支持客户端单例长连接池复用与启动预热） |
| **存储与基础设施** | 关系型数据库（生产 PostgreSQL 15+ / 轻量 SQLite）+ Redis + Zilliz Cloud / Milvus（`BAAI/bge-m3` 1024 维 + 关键词混合降级）+ Docker Compose（支持 2C2G 2 容器精简部署） |

---

## 🔌 标准 MCP（Model Context Protocol）工具服务

基于官方 Python `mcp` SDK（`MCPServer`）搭建，同时支持 **Streamable HTTP JSON-RPC 2.0（`POST /mcp`）** 与 **独立 `stdio` 进程传输（`python -m app.mcp_server.server --transport stdio`）**，可直接被 LangGraph Agent、Cursor、Claude Desktop 等标准 MCP 客户端发现和调用：

| MCP 工具名 | 业务能力 | 数据来源与降级策略 |
| :--- | :--- | :--- |
| `get_energy_storage_realtime` | 电站实时功率、负荷率、SOC/SOH、温度与告警 | 支持 `ENERGY_PLATFORM_API_URL` 真实接入；无物理桩体时自动切换数据库联动遥测仿真（标注 `telemetry_simulator`） |
| `get_power_market_tariff` | 多省市分时电价、当前北京时间所处尖峰/峰/平/谷及套利策略 | 上海 / 广东 / 浙江工商业分时电价表 + 实时小时动态计算 |
| `get_weather_advisory` | 区域实时天气与高温/寒潮/暴雨特巡预警 | 优先 **高德实时天气 API** → 自动降级免费 **Open-Meteo 实时气象 API** → 离线兜底（10 分钟 TTL 缓存） |
| `get_station_equipment_health` | 站点充电桩在线率、故障数与逾期消缺工单统计 | 实时查询业务数据库（`database_live`） |
| `plan_station_route` | 真实驾车公里数、路况预计耗时、红绿灯数与一键导航链接 | 优先 **高德驾车路径规划 API v3** → 自动降级免费 **OSRM 开源路网** → Haversine 兜底（10 分钟 TTL 缓存） |

**Cursor / Claude Desktop 原生挂载示例（`mcpServers`）：**

```json
{
  "mcpServers": {
    "charging-ops-platform": {
      "command": "python",
      "args": ["-m", "app.mcp_server.server", "--transport", "stdio"],
      "cwd": "d:/充电桩运维新项目/backend"
    }
  }
}
```

---

## 📁 目录结构

```text
├── backend/                     # FastAPI + LangGraph + RAG + MCP + Celery 后端服务
│   ├── app/
│   │   ├── api/v1/              # 全部 REST & WebSocket 接口
│   │   ├── agents/              # LangGraph 状态机、CP-SAT/MILP 求解器、多轮 ReAct Copilot、RAG 技能考核引擎
│   │   ├── core/                # 配置、异步数据库、JWT/RBAC 四级权限、缓存限流、种子数据
│   │   ├── mcp_server/          # 官方 MCP SDK 标准工具服务（stdio + HTTP JSON-RPC 2.0，5 大工具）
│   │   ├── models/              # 33 张核心业务、多轮 AI 会话、技能考核与系统管理 ORM 模型
│   │   ├── rag/                 # 多格式文档解析、SiliconFlow bge-m3 + Zilliz Cloud 权限预过滤混合检索（支持关键词兜底）
│   │   ├── services/            # 工单拆单、故障核查、请假改派、Excel 导出、个人/群聊飞书卡片推送
│   │   └── tasks/               # 定时巡检提醒与周期报告任务
│   └── tests/                   # 端到端自动化测试与 AI 评测基准脚本
├── frontend/
│   ├── admin-web/               # PC 平台总控管理后台（端口 15173，含全局悬浮 Copilot 与考核管理）
│   ├── staff-h5/                # 一线运维员手机端 H5（端口 15174，含高德地图、AI Copilot 与在线考核）
│   └── miniprogram/             # 原生微信小程序工程
├── deploy/                      # 生产全栈 deploy/docker-compose.yml & 2C2G 两容器精简 deploy/docker-compose.lite.yml
├── docs/                        # 需求、架构、规则、部署、运维、评测与测试报告全套文档
├── .env.example                 # 环境变量模板（含 DeepSeek / 智谱 GLM / 高德 / 飞书配置项）
├── 一键启动.bat / 一键停止.bat   # Windows 本地一键启动与停止脚本
├── 重置演示数据.bat              # 一键恢复至完整演示初始状态（重置预警、待派工单与考核环境）
└── 充电桩运维AI平台_精剪成品.mp4 # 项目 6 分 29 秒全链路演示视频
```

---

## 🚀 快速启动

### 方式一：Windows 一键启动（推荐本地体验）

1. 复制环境变量模板并按需填入你的 API Key（不填也能以内置演示模式正常启动）：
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

### 方式三：生产容器全栈部署

```bash
cp .env.example .env
docker compose -f deploy/docker-compose.yml up -d --build
```

### 方式四：2 核 2G 轻量一键部署（仅 `backend + nginx` 2 个容器）

适合学生机/轻量云服务器演示全套功能（使用 SQLite + 本地存储 + 云端 BGE-M3 / Zilliz Cloud / 大模型）：

```bash
cp .env.example .env  # 按需填入 LLM / 高德 / Zilliz / Embedding Key
docker compose -f deploy/docker-compose.lite.yml up -d --build
# 管理后台: http://服务器IP:18080   员工端 H5: http://服务器IP:18081
```

---

## 🔐 预置演示账号（统一密码：`Admin@123`）

| 终端 | 账号 | 角色 | 使用场景 |
| :--- | :--- | :--- | :--- |
| **PC 管理后台 (`:15173`)** | `admin` | 平台调度管理员 | 全局大盘、AI 一键排班、全局悬浮 Copilot（工具溯源+跨页联动）、RAG 技能考核出题下发、故障核查、请假改派、资产台账、历史报告对比与飞书群播报 |
| **员工端 H5 (`:15174`)** | `staff01` | 运维员 · 李明（张江站） | 高德实景桩点地图、接单与 GPS 签到拍照、**AI Copilot（业绩/高德多单路线/个人飞书汇报卡片/对话刷题）**、知识库技能考核在线答题、故障上报与请假 |
| **员工端 H5 (`:15174`)** | `staff04` | 运维员 · 陈刚（虹桥站） | 演示多站并行派单与请假在途工单改派接收 |
| **员工端 H5 (`:15174`)** | `staff02` ~ `staff12` | 华东 / 大湾区运维团队 | 同城智能负载均衡排班与高压电工资质匹配 |
