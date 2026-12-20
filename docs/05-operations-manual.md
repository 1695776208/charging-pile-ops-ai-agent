# 05. 运维手册（监控、告警与故障应急处理）

## 1. 可观测性体系
1. **LangSmith / Langfuse LLM 追踪**：在 `.env` 或 K8s ConfigMap/Secret 中开启 `LANGCHAIN_TRACING_V2=true`、`LANGCHAIN_PROJECT=maintenance-agent`，即可追踪每个 LangGraph 节点输入输出、Token 成本与延迟。
2. **Prometheus + Grafana**：后端暴露 `/metrics` 指标端点，导入 `deploy/monitoring/grafana-dashboard.json` 监控 API QPS、错误率、LangGraph 节点耗时分布、方案下发量与重排频率。
3. **六维全链路审计日志**：在管理后台「规则配置与监控审计」按 `operation` / `login` / `rule_change` / `plan_audit` / `dispatch_audit` / `ai_audit` 分类检索。

## 2. 告警规则与应急处置（对应 `deploy/monitoring/alert_rules.yml`）
| 告警项 | 触发条件 | 应急处置 SOP |
| :--- | :--- | :--- |
| `HighApiErrorRate` | 5xx 错误率 > 5% | 检查后端日志与数据库连接池；必要时触发 K8s HPA 扩容 |
| `AgentWorkflowFailures` | `workflow_failed` 递增 | 查询 `ai_agent_trace` 定位失败节点，核对站台/人员排班数据完整性 |
| `LLMCallErrorsSpike` | 5分钟内 LLM 异常 >=3 次 | 平台已自动故障切换至备用模型（智谱 GLM）或确定性降级，请检查外部 API 额度与网络连通性 |
| `FrequentExceptionReplanning` | 30分钟内重排 >=5 次 | 排查站点极端天气或人员批量缺勤，确认 `max_replan_count` 熔断生效 |
| `SolverNodeSlowLatency` | 求解节点均值 > 5s | 检查单次调度站点数与约束配置，适当调高 `cpsat_timeout_seconds` 或分批调度 |
