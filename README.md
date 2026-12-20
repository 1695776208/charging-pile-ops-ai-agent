# 充电桩运维管理 AI Agent 平台

面向充电桩与光储充一体化电站场景的全栈企业级 AI 运维调度平台。系统采用基于 **LangChain / LangGraph** 二次开发的**五层解耦架构**（接口层 / 服务层 / Agent 编排层 / 工具层 / 适配层），打通 **PC 管理总控台（Vue 3 + TypeScript + Ant Design Vue）** 与 **一线运维员工端 H5（Vue 3 + Leaflet 高德地图）** 双端实时联动，实现从**智能预警 → AI 一键排班 → 手机端接单/签到/巡检/报修 → 故障核查转消缺 → 请假自动改派 → 运维报告生成与飞书实时推送**的完整运维闭环。

---

## 🎬 完整功能演示视频（9 分钟精剪版）

- **成品演示视频**：[充电桩运维AI平台_精剪成品.mp4](./充电桩运维AI平台_精剪成品.mp4)（1080p 高清 · 含章节导览、架构浮层、8x 求解快进与实景飞书群推送）
- **演示章节导览**：
  - `00:02` 五层解耦架构与核心技术栈总览
  - `00:41` 业务痛点、5 类巡检规则模板、预警阈值、RBAC 四级权限与 RAG 知识库上传
  - `02:22` 站点与充电桩资产台账管理（含灭火器/监控配置）
  - `02:39` **核心闭环**：工作台智能预警 → AI 生成 3 套排班方案对比 → 员工端 H5 地图/GPS 签到/拍照巡检/AI 知识库问答 → 后台验收 → 寒潮特巡与请假自动改派
  - `06:59` 突发故障核查属实 → 自动转消缺单 → AI 一键派发与取消兜底
  - `07:47` 运营统计导出、AI 运维报告生成、**飞书群机器人实时推送**、多期历史对比与 AI 追问排障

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
| **AI Agent 引擎** | LangChain / LangGraph 二次开发多 Agent 编排 + OR-Tools 混合求解器 + RAG 知识库 + MCP 工具层 |
| **大模型双引擎** | 主引擎 **DeepSeek** + 备用自动故障切换 **智谱 GLM**（支持 `.env` 一键切换） |
| **存储与基础设施** | 关系型数据库（生产 PostgreSQL 15+ / 本地零配置 SQLite）+ Redis + Milvus 向量库 + MinIO + Docker Compose / K8s |

---

## 📁 目录结构

```text
├── backend/                     # FastAPI + LangGraph + RAG + MCP + Celery 后端服务
│   ├── app/
│   │   ├── api/v1/              # 全部 REST & WebSocket 接口
│   │   ├── agents/              # LangGraph 状态机、多 Agent 协同、CP-SAT/MILP 求解器
│   │   ├── core/                # 配置、异步数据库、JWT/RBAC 四级权限、缓存限流、种子数据
│   │   ├── mcp_server/          # 统一运营平台 MCP Tool 服务（气象/负荷/电价/设备健康）
│   │   ├── models/              # 29 张核心业务、AI 与系统管理 ORM 模型
│   │   ├── rag/                 # 多格式文档解析与权限过滤混合检索
│   │   ├── services/            # 工单拆单、故障核查、请假改派、Excel 导出、飞书推送
│   │   └── tasks/               # 定时巡检提醒与周期报告任务
│   └── tests/                   # 端到端自动化测试与 AI 评测基准脚本
├── frontend/
│   ├── admin-web/               # PC 平台总控管理后台（端口 15173）
│   ├── staff-h5/                # 一线运维员手机端 H5（端口 15174，含实时站点地图）
│   └── miniprogram/             # 原生微信小程序工程
├── deploy/                      # Docker Compose / Kubernetes / Nginx / Prometheus / PostgreSQL DDL
├── docs/                        # 需求、架构、规则、部署、运维、评测与测试报告全套文档
├── .env.example                 # 环境变量模板（含 DeepSeek / 智谱 GLM / 飞书 Webhook 配置项）
├── 一键启动.bat / 一键停止.bat   # Windows 本地一键启动与停止脚本
└── 充电桩运维AI平台_精剪成品.mp4 # 项目完整演示视频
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

---

## 🔐 预置演示账号（统一密码：`Admin@123`）

| 终端 | 账号 | 角色 | 使用场景 |
| :--- | :--- | :--- | :--- |
| **PC 管理后台 (`:15173`)** | `admin` | 平台调度管理员 | 全局大盘、AI 一键排班、工单与故障核查、请假改派、资产台账、模板/规则/RBAC 权限、统计报告与飞书推送 |
| **员工端 H5 (`:15174`)** | `staff01` | 运维员 · 李明（张江站） | 站点实时地图、接单与 GPS 签到、逐项巡检拍照留档、突发故障上报、请假申请、AI 运维知识库问答 |
| **员工端 H5 (`:15174`)** | `staff04` | 运维员 · 陈刚（虹桥站） | 演示多站并行派单与请假在途工单改派接收 |
| **员工端 H5 (`:15174`)** | `staff02` ~ `staff12` | 华东 / 大湾区运维团队 | 同城智能负载均衡排班与高压电工资质匹配 |
