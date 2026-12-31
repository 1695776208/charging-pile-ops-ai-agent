"""100,000-Row Database Indexing & Deep Pagination (OFFSET vs Keyset Cursor) Benchmark.

Creates an isolated temporary SQLite database (does NOT touch live `charging_ops.db`),
populates:
  - 100,000 `work_order` rows
  - 100,000 `work_order_subtask` rows
  -  50,000 `fault_report` rows

Measures real `EXPLAIN QUERY PLAN` + median latency (ms) across 15 repetitions:
  - BEFORE composite indexes (legacy single-column / unindexed scan)
  - AFTER composite indexes (`ix_wo_proj_status_created_id`, `ix_wo_inspector_status_created`,
    `ix_subtask_assignee_plan_status`, `ix_fault_station_level_created`)
  - Deep Pagination: `OFFSET 20000 LIMIT 20` vs Keyset Cursor `(created_at, id) < (?, ?) LIMIT 20`

Outputs:
  - `backend/evals/db_index_cursor_benchmark.md`
  - `backend/evals/db_index_cursor_benchmark.json`
"""
from __future__ import annotations

import json
import random
import sqlite3
import statistics
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parents[1]
REPORT_MD = BASE_DIR / "evals" / "db_index_cursor_benchmark.md"
REPORT_JSON = BASE_DIR / "evals" / "db_index_cursor_benchmark.json"


def _explain(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...]) -> str:
    rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
    return " | ".join(str(r[-1]) for r in rows)


def _measure(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...], runs: int = 15) -> dict[str, Any]:
    # 1 warmup
    rows = conn.execute(sql, params).fetchall()
    times: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        rows = conn.execute(sql, params).fetchall()
        times.append((time.perf_counter() - t0) * 1000.0)
    times.sort()
    return {
        "rows": len(rows),
        "median_ms": round(statistics.median(times), 3),
        "p95_ms": round(times[min(len(times) - 1, int(len(times) * 0.95))], 3),
        "plan": _explain(conn, sql, params),
    }


def run_benchmark() -> dict[str, Any]:
    rng = random.Random(2026)
    with tempfile.TemporaryDirectory(prefix="charging_db_bench_") as tmp:
        db_path = Path(tmp) / "bench_100k.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=OFF")

        conn.executescript(
            """
            CREATE TABLE work_order (
                id TEXT PRIMARY KEY,
                order_no TEXT UNIQUE,
                project_id TEXT,
                station_id TEXT,
                inspector_id TEXT,
                status TEXT,
                time_status TEXT,
                created_at TEXT
            );
            CREATE TABLE work_order_subtask (
                id TEXT PRIMARY KEY,
                work_order_id TEXT,
                assignee_id TEXT,
                plan_date TEXT,
                status TEXT
            );
            CREATE TABLE fault_report (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                station_id TEXT,
                fault_level TEXT,
                status TEXT,
                created_at TEXT
            );
            """
        )

        # Populate 100,000 work orders + 100,000 subtasks + 50,000 fault reports
        projects = [f"proj-{i}" for i in range(1, 5)]
        stations = [f"st-{i:02d}" for i in range(1, 13)]
        inspectors = [f"staff-{i:02d}" for i in range(1, 21)]
        statuses = ["待派单", "待接单", "待完成", "已完成", "已取消"]
        t_statuses = ["正常", "正常", "正常", "紧急", "逾期"]
        levels = ["一般", "一般", "严重", "危急"]
        f_statuses = ["待核查", "核查通过", "核查驳回"]

        base_ts = datetime(2025, 1, 1, 0, 0, 0)
        t_ins = time.perf_counter()

        wo_rows = []
        sub_rows = []
        for i in range(100_000):
            ts = (base_ts + timedelta(seconds=i * 315)).isoformat()
            pid = projects[i % len(projects)]
            sid = stations[i % len(stations)]
            uid = inspectors[i % len(inspectors)]
            st = statuses[i % len(statuses)]
            tst = t_statuses[i % len(t_statuses)]
            wo_id = f"wo-{i:06d}"
            wo_rows.append((wo_id, f"WO-{i:06d}", pid, sid, uid, st, tst, ts))
            pdate = (base_ts + timedelta(days=i % 365)).strftime("%Y-%m-%d")
            sub_rows.append((f"sub-{i:06d}", wo_id, uid, pdate, "已完成" if i % 3 else "待完成"))

        fault_rows = []
        for i in range(50_000):
            ts = (base_ts + timedelta(seconds=i * 600)).isoformat()
            fault_rows.append(
                (
                    f"flt-{i:06d}",
                    projects[i % len(projects)],
                    stations[i % len(stations)],
                    levels[i % len(levels)],
                    f_statuses[i % len(f_statuses)],
                    ts,
                )
            )

        conn.executemany("INSERT INTO work_order VALUES (?,?,?,?,?,?,?,?)", wo_rows)
        conn.executemany("INSERT INTO work_order_subtask VALUES (?,?,?,?,?)", sub_rows)
        conn.executemany("INSERT INTO fault_report VALUES (?,?,?,?,?,?)", fault_rows)
        conn.commit()
        insert_sec = round(time.perf_counter() - t_ins, 2)

        # Grab a real deep-page cursor anchor (at offset 4,000 inside project=proj-1, status=待完成 -> ~5,000 matching rows;
        # and global offset 80,000 across all 100,000 rows)
        anchor_global = conn.execute(
            "SELECT created_at, id FROM work_order ORDER BY created_at DESC, id DESC LIMIT 1 OFFSET 79999"
        ).fetchone()
        anchor_scoped = conn.execute(
            "SELECT created_at, id FROM work_order WHERE project_id=? AND status=? ORDER BY created_at DESC, id DESC LIMIT 1 OFFSET 3999",
            ("proj-1", "待完成"),
        ).fetchone()

        # Define benchmark queries
        queries = [
            {
                "name": "Q1. 项目+状态筛选最新20条工单 (最左前缀+消filesort)",
                "sql": "SELECT id, order_no, status, created_at FROM work_order WHERE project_id=? AND status=? ORDER BY created_at DESC, id DESC LIMIT 20",
                "params": ("proj-1", "待完成"),
            },
            {
                "name": "Q2. 员工端H5「我的待办工单」按时间倒序Top20",
                "sql": "SELECT id, order_no, status, created_at FROM work_order WHERE inspector_id=? AND status=? ORDER BY created_at DESC LIMIT 20",
                "params": ("staff-05", "待完成"),
            },
            {
                "name": "Q3. 单人单日工单负荷统计 (排班硬约束覆盖索引)",
                "sql": "SELECT COUNT(*) FROM work_order_subtask WHERE assignee_id=? AND plan_date=? AND status=?",
                "params": ("staff-05", "2025-06-15", "待完成"),
            },
            {
                "name": "Q4. 场站危急故障历史倒序Top20",
                "sql": "SELECT id, fault_level, status, created_at FROM fault_report WHERE station_id=? AND fault_level=? ORDER BY created_at DESC LIMIT 20",
                "params": ("st-03", "危急"),
            },
            {
                "name": "Q5-A. 深分页旧方案: 全量第4001页 (OFFSET 80000 LIMIT 20)",
                "sql": "SELECT id, order_no, created_at FROM work_order ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET 80000",
                "params": (),
            },
            {
                "name": "Q5-B. 深分页新方案: 全量第4001页 Keyset游标分页 (行值元组比较)",
                "sql": "SELECT id, order_no, created_at FROM work_order WHERE (created_at, id) < (?, ?) ORDER BY created_at DESC, id DESC LIMIT 20",
                "params": (anchor_global[0], anchor_global[1]),
            },
            {
                "name": "Q6-A. 项目内深分页旧方案 (OFFSET 4000 LIMIT 20)",
                "sql": "SELECT id, order_no, created_at FROM work_order WHERE project_id=? AND status=? ORDER BY created_at DESC, id DESC LIMIT 20 OFFSET 4000",
                "params": ("proj-1", "待完成"),
            },
            {
                "name": "Q6-B. 项目内深分页新方案 Keyset游标分页 (行值元组比较)",
                "sql": "SELECT id, order_no, created_at FROM work_order WHERE project_id=? AND status=? AND (created_at, id) < (?, ?) ORDER BY created_at DESC, id DESC LIMIT 20",
                "params": ("proj-1", "待完成", anchor_scoped[0], anchor_scoped[1]),
            },
        ]

        # Phase 1: Baseline (legacy single-column indexes only, no composite indexes)
        conn.executescript(
            """
            CREATE INDEX ix_legacy_wo_status ON work_order (status);
            CREATE INDEX ix_legacy_wo_proj ON work_order (project_id);
            CREATE INDEX ix_legacy_wo_insp ON work_order (inspector_id);
            CREATE INDEX ix_legacy_sub_assignee ON work_order_subtask (assignee_id);
            CREATE INDEX ix_legacy_flt_station ON fault_report (station_id);
            ANALYZE;
            """
        )
        before_results = {q["name"]: _measure(conn, q["sql"], q["params"]) for q in queries}

        # Phase 2: Add production composite indexes (matching entities.py)
        conn.executescript(
            """
            CREATE INDEX ix_wo_created_id ON work_order (created_at DESC, id DESC);
            CREATE INDEX ix_wo_proj_status_created_id ON work_order (project_id, status, created_at DESC, id DESC);
            CREATE INDEX ix_wo_inspector_status_created ON work_order (inspector_id, status, created_at DESC);
            CREATE INDEX ix_subtask_assignee_plan_status ON work_order_subtask (assignee_id, plan_date, status);
            CREATE INDEX ix_fault_station_level_created ON fault_report (station_id, fault_level, created_at DESC);
            ANALYZE;
            """
        )
        after_results = {q["name"]: _measure(conn, q["sql"], q["params"]) for q in queries}

        # Verify OFFSET vs Cursor return exact identical 20 rows!
        r_off = conn.execute(queries[4]["sql"], queries[4]["params"]).fetchall()
        r_cur = conn.execute(queries[5]["sql"], queries[5]["params"]).fetchall()
        global_exact_match = r_off == r_cur

        r_soff = conn.execute(queries[6]["sql"], queries[6]["params"]).fetchall()
        r_scur = conn.execute(queries[7]["sql"], queries[7]["params"]).fetchall()
        scoped_exact_match = r_soff == r_scur

        conn.close()

    rows_summary: list[dict[str, Any]] = []
    for q in queries:
        nm = q["name"]
        b = before_results[nm]
        a = after_results[nm]
        speedup = round(b["median_ms"] / max(a["median_ms"], 0.001), 1)
        rows_summary.append(
            {
                "query": nm,
                "before_median_ms": b["median_ms"],
                "after_median_ms": a["median_ms"],
                "speedup_x": speedup,
                "before_plan": b["plan"],
                "after_plan": a["plan"],
            }
        )

    # Also compute direct OFFSET vs Keyset speedup (after indexing)
    q5_off = after_results["Q5-A. 深分页旧方案: 全量第4001页 (OFFSET 80000 LIMIT 20)"]["median_ms"]
    q5_cur = after_results["Q5-B. 深分页新方案: 全量第4001页 Keyset游标分页 (行值元组比较)"]["median_ms"]
    q6_off = after_results["Q6-A. 项目内深分页旧方案 (OFFSET 4000 LIMIT 20)"]["median_ms"]
    q6_cur = after_results["Q6-B. 项目内深分页新方案 Keyset游标分页 (行值元组比较)"]["median_ms"]

    report = {
        "dataset": {
            "work_order_rows": 100_000,
            "work_order_subtask_rows": 100_000,
            "fault_report_rows": 50_000,
            "seed_time_sec": insert_sec,
        },
        "equivalence_verified": {
            "global_offset_vs_cursor_exact_match": global_exact_match,
            "scoped_offset_vs_cursor_exact_match": scoped_exact_match,
        },
        "cursor_vs_offset_speedup": {
            "global_page_4001": {"offset_ms": q5_off, "cursor_ms": q5_cur, "speedup_x": round(q5_off / max(q5_cur, 0.001), 1)},
            "scoped_page_201": {"offset_ms": q6_off, "cursor_ms": q6_cur, "speedup_x": round(q6_off / max(q6_cur, 0.001), 1)},
        },
        "benchmarks": rows_summary,
    }

    REPORT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    md = [
        "# 《充电桩运维新项目》25 万行数据库联合索引与 Keyset 游标深分页实测压测报告",
        "",
        "## 一、压测数据规模（隔离临时库，零污染业务库）",
        "- `work_order`：**100,000 条**（4 项目 / 12 场站 / 20 运维员 / 5 状态）",
        "- `work_order_subtask`：**100,000 条**",
        "- `fault_report`：**50,000 条**",
        f"- 游标分页 vs OFFSET 结果 100% 逐行一致校验：全量第 4001 页=`{global_exact_match}`，项目内第 201 页=`{scoped_exact_match}`",
        "",
        "## 二、联合索引优化前后实测对比（单列旧索引 vs 生产联合索引）",
        "",
        "| 业务查询场景 | 优化前中位耗时 (ms) | 优化后中位耗时 (ms) | 加速倍数 | 优化后执行计划（`EXPLAIN QUERY PLAN`） |",
        "| :--- | :---: | :---: | :---: | :--- |",
    ]
    for r in rows_summary:
        md.append(
            f"| {r['query']} | {r['before_median_ms']} ms | **{r['after_median_ms']} ms** | **{r['speedup_x']}x** | `{r['after_plan']}` |"
        )

    md += [
        "",
        "## 三、深分页正面 PK：`OFFSET` vs `Keyset 游标分页`（同等索引条件）",
        "",
        "| 深分页场景 | `OFFSET` 耗时 | `Keyset Cursor` 耗时 | 加速倍数 |",
        "| :--- | :---: | :---: | :---: |",
        f"| 全量 10 万工单第 4001 页（`OFFSET 80000`） | {q5_off} ms | **{q5_cur} ms** | **{round(q5_off / max(q5_cur, 0.001), 1)}x** |",
        f"| 单项目筛选后第 201 页（`OFFSET 4000`） | {q6_off} ms | **{q6_cur} ms** | **{round(q6_off / max(q6_cur, 0.001), 1)}x** |",
    ]
    REPORT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = run_benchmark()
    print("=== 250k-Row DB Index & Cursor Pagination Benchmark ===")
    for b in rep["benchmarks"]:
        print(f"  {b['query']}: {b['before_median_ms']}ms -> {b['after_median_ms']}ms ({b['speedup_x']}x)")
    print("OFFSET vs Cursor:", rep["cursor_vs_offset_speedup"])
    print("Exact row match:", rep["equivalence_verified"])
    print(f"Saved report -> {REPORT_MD}")
