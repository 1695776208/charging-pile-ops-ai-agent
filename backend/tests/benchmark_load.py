"""Concurrency stress test & AI Agent evaluation benchmark (Section 12 Deliverables #6 & #9)."""
from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import reconfigure_database  # noqa: E402
from app.main import app  # noqa: E402


def run_benchmark() -> dict:
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "bench.db"
        reconfigure_database(f"sqlite+aiosqlite:///{db_path.as_posix()}")

        with TestClient(app) as client:
            login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "Admin@123"})
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            # 1. Concurrency Benchmark (60 concurrent API reads across work-orders, statistics, faults)
            endpoints = ["/api/v1/work-orders", "/api/v1/statistics", "/api/v1/faults", "/api/v1/admin/assets"]
            latencies_ms = []
            success_cnt = 0
            t_start = time.perf_counter()

            def _hit(idx: int):
                ep = endpoints[idx % len(endpoints)]
                t0 = time.perf_counter()
                r = client.get(ep, headers=headers)
                return r.status_code == 200, (time.perf_counter() - t0) * 1000

            with ThreadPoolExecutor(max_workers=8) as pool:
                for ok, ms in pool.map(_hit, range(64)):
                    if ok:
                        success_cnt += 1
                    latencies_ms.append(ms)

            total_s = time.perf_counter() - t_start
            latencies_ms.sort()

            # 2. AI Agent Quality & Latency Benchmark
            diag_cases = [
                ("直流快充桩满载功率模块过温82℃告警", "滤网"),
                ("液冷超充桩直流母线绝缘阻抗偏低IMD告警", "绝缘"),
                ("重卡充电桩BMS通信超时错误码E204", "CAN"),
            ]
            diag_hits = 0
            diag_ms = []
            for desc_text, expected_kw in diag_cases:
                t0 = time.perf_counter()
                resp = client.post("/api/v1/ai/fault/diagnose", headers=headers, json={"description": desc_text})
                diag_ms.append((time.perf_counter() - t0) * 1000)
                body = json.dumps(resp.json(), ensure_ascii=False)
                if resp.status_code == 200 and expected_kw in body:
                    diag_hits += 1

            # 3. Report Generation & Multi-Plan Solver Check
            t0 = time.perf_counter()
            rep = client.post("/api/v1/ai/report/generate", headers=headers, json={"report_type": "weekly", "push_channels": ["in_app"]})
            rep_ms = (time.perf_counter() - t0) * 1000
            rep_json = rep.json()
            required_sections = ["overview", "charge_discharge", "device_diagnosis", "anomalies", "root_cause", "suggestions"]
            section_coverage = sum(1 for k in required_sections if k in (rep_json.get("content") or {}))

            return {
                "concurrency_benchmark": {
                    "total_requests": 64,
                    "concurrency": 8,
                    "success_rate_pct": round(success_cnt / 64 * 100, 2),
                    "throughput_rps": round(64 / total_s, 1),
                    "p50_ms": round(statistics.median(latencies_ms), 2),
                    "p95_ms": round(latencies_ms[int(len(latencies_ms) * 0.95) - 1], 2),
                    "avg_ms": round(statistics.mean(latencies_ms), 2),
                },
                "ai_agent_evaluation": {
                    "root_cause_cases": len(diag_cases),
                    "root_cause_accuracy_pct": round(diag_hits / len(diag_cases) * 100, 1),
                    "avg_diagnosis_ms": round(statistics.mean(diag_ms), 2),
                    "report_section_completeness_pct": round(section_coverage / len(required_sections) * 100, 1),
                    "report_generation_ms": round(rep_ms, 2),
                },
            }


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), ensure_ascii=False, indent=2))
