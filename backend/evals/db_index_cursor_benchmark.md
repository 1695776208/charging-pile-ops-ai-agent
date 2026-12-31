# 《充电桩运维新项目》25 万行数据库联合索引与 Keyset 游标深分页实测压测报告

## 一、压测数据规模（隔离临时库，零污染业务库）
- `work_order`：**100,000 条**（4 项目 / 12 场站 / 20 运维员 / 5 状态）
- `work_order_subtask`：**100,000 条**
- `fault_report`：**50,000 条**
- 游标分页 vs OFFSET 结果 100% 逐行一致校验：全量第 4001 页=`True`，项目内第 201 页=`True`

## 二、联合索引优化前后实测对比（单列旧索引 vs 生产联合索引）

| 业务查询场景 | 优化前中位耗时 (ms) | 优化后中位耗时 (ms) | 加速倍数 | 优化后执行计划（`EXPLAIN QUERY PLAN`） |
| :--- | :---: | :---: | :---: | :--- |
| Q1. 项目+状态筛选最新20条工单 (最左前缀+消filesort) | 10.666 ms | **0.016 ms** | **666.6x** | `SEARCH work_order USING INDEX ix_wo_proj_status_created_id (project_id=? AND status=?)` |
| Q2. 员工端H5「我的待办工单」按时间倒序Top20 | 6.932 ms | **0.006 ms** | **1155.3x** | `SEARCH work_order USING INDEX ix_wo_inspector_status_created (inspector_id=? AND status=?)` |
| Q3. 单人单日工单负荷统计 (排班硬约束覆盖索引) | 4.82 ms | **0.005 ms** | **964.0x** | `SEARCH work_order_subtask USING COVERING INDEX ix_subtask_assignee_plan_status (assignee_id=? AND plan_date=? AND status=?)` |
| Q4. 场站危急故障历史倒序Top20 | 2.987 ms | **0.005 ms** | **597.4x** | `SEARCH fault_report USING INDEX ix_fault_station_level_created (station_id=? AND fault_level=?)` |
| Q5-A. 深分页旧方案: 全量第4001页 (OFFSET 80000 LIMIT 20) | 84.297 ms | **3.278 ms** | **25.7x** | `SCAN work_order USING INDEX ix_wo_created_id` |
| Q5-B. 深分页新方案: 全量第4001页 Keyset游标分页 (行值元组比较) | 14.129 ms | **0.014 ms** | **1009.2x** | `SEARCH work_order USING INDEX ix_wo_created_id ((created_at,id)<(?,?))` |
| Q6-A. 项目内深分页旧方案 (OFFSET 4000 LIMIT 20) | 12.244 ms | **0.138 ms** | **88.7x** | `SEARCH work_order USING INDEX ix_wo_proj_status_created_id (project_id=? AND status=?)` |
| Q6-B. 项目内深分页新方案 Keyset游标分页 (行值元组比较) | 10.047 ms | **0.015 ms** | **669.8x** | `SEARCH work_order USING INDEX ix_wo_proj_status_created_id (project_id=? AND status=? AND (created_at,id)<(?,?))` |

## 三、深分页正面 PK：`OFFSET` vs `Keyset 游标分页`（同等索引条件）

| 深分页场景 | `OFFSET` 耗时 | `Keyset Cursor` 耗时 | 加速倍数 |
| :--- | :---: | :---: | :---: |
| 全量 10 万工单第 4001 页（`OFFSET 80000`） | 3.278 ms | **0.014 ms** | **234.1x** |
| 单项目筛选后第 201 页（`OFFSET 4000`） | 0.138 ms | **0.015 ms** | **9.2x** |
