# 04. 部署文档（环境划分、Docker、Kubernetes 与初始化）

## 1. 四环境划分
- `dev`：本地开发环境，支持零配置 SQLite + 内存缓存 + LLM 离线确定性降级，秒级启动；
- `test`：测试环境，Docker Compose 全组件联调与自动化 E2E 回归；
- `staging`：预生产环境，接入真实 PostgreSQL/Redis/RabbitMQ/MinIO/DeepSeek 或 Qwen API 压测；
- `prod`：Kubernetes 生产集群，启用 `HorizontalPodAutoscaler`（3~20 副本自动扩缩容）与独立 Secret 管理。

## 2. Docker Compose 一键部署
```bash
cp .env.example .env
# 如需启用真实大模型，填写 DeepSeek (LLM_API_KEY) 与智谱 GLM (ZHIPU_API_KEY)
# 如需启用 LangSmith 追踪，填写 LANGCHAIN_TRACING_V2=true 与 LANGCHAIN_API_KEY
docker compose -f deploy/docker-compose.yml up -d --build
```
访问入口（经 Nginx API 网关）：
- 管理后台：`http://localhost:8080/`
- 员工端 H5：`http://localhost:8080/h5/`
- 后端 OpenAPI：`http://localhost:8080/api/v1/...`（直连 `http://localhost:8000/docs`）
- Prometheus：`http://localhost:9090` ｜ Grafana：`http://localhost:3000`

## 3. Kubernetes 集群部署
```bash
# 1. 替换 deploy/k8s/k8s-all.yaml 中的 Secret 占位符与镜像地址
kubectl apply -f deploy/k8s/k8s-all.yaml
# 2. 校验 Pod 与 HPA 状态
kubectl -n charging-ops-prod get pods,svc,hpa,ingress
```
数据库初始化脚本：`deploy/sql/init.sql`（首次启动 PostgreSQL 自动执行，应用启动时 `seed_initial_data` 幂等补齐演示与字典数据）。
