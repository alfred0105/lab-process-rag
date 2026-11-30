"""Measure JEV rule-selector latency using source-linked literature rows."""
from __future__ import annotations

import csv
import json
import platform
import statistics
import sys
import time
from pathlib import Path

from app.services.tool_registry import recommend_tools

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/research-data/cross-domain-process-outcomes.csv"
REPORT = ROOT / "backend/reports/jev_selector_latency.json"
REPEATS_PER_ROW = 40

# 문헌 표의 변수명에 들어 있는 단위만 전달한다. 추정 단위나 재료 물성은 추가하지 않는다.
UNITS = {
    "temperature_C": "°C",
    "hydrothermal_temperature_C": "°C",
    "annealing_temperature_C": "°C",
    "residence_time_min": "min",
    "hydrothermal_time_h": "h",
    "annealing_time_h": "h",
    "mixing_or_aging_time_h": "h",
    "agitation_rpm": "rpm",
    "shaking_speed_rpm": "rpm",
    "catalyst_mass_g": "g",
    "catalyst_dose_mg": "mg",
    "ciprofloxacin_concentration_mg_L": "mg/L",
    "pH": "pH",
}


def main() -> None:
    if not SOURCE.is_file():
        raise FileNotFoundError(f"Source-linked process data not found: {SOURCE}")

    cases: list[tuple[dict, str]] = []
    with SOURCE.open(encoding="utf-8", newline="") as source:
        for index, row in enumerate(csv.DictReader(source), start=1):
            factors = json.loads(row["factors_json"])
            variables = [
                {"name": name, "value": str(value), "unit": UNITS.get(name, "")}
                for name, value in factors.items()
            ]
            # 연구별 공정군과 인자만 앱 상태 형식에 투영한다. 결과나 성공 라벨은 선택기에 전달하지 않는다.
            record = {
                "id": index,
                "demo": False,
                "status": "literature_reference",
                "steps": [{"name": row["process_family"], "order_index": 0, "variables": variables}],
                "materials": [],
                "results": [],
            }
            cases.append((record, row["process_family"]))

    if not cases:
        raise ValueError("No source-linked process rows were available for the benchmark.")

    # 초기 인터프리터·모듈 지연을 warm-up에서 빼고, 매 샘플의 개별 wall time을 기록한다.
    for record, goal in cases[: min(10, len(cases))]:
        recommend_tools(record, [], goal=goal)

    latency_ms: list[float] = []
    action_counts: dict[str, int] = {}
    for record, goal in cases:
        for _ in range(REPEATS_PER_ROW):
            started = time.perf_counter_ns()
            result = recommend_tools(record, [], goal=goal)
            latency_ms.append((time.perf_counter_ns() - started) / 1_000_000)
            action = result["decision"]["action"]
            action_counts[action] = action_counts.get(action, 0) + 1

    ranked = sorted(latency_ms)
    percentile_95 = ranked[max(0, (95 * len(ranked) + 99) // 100 - 1)]
    percentile_99 = ranked[max(0, (99 * len(ranked) + 99) // 100 - 1)]
    report = {
        "benchmark": "RuleBasedDecisionPolicy selector latency only",
        "source": "docs/research-data/cross-domain-process-outcomes.csv",
        "source_rows": len(cases),
        "selector_calls": len(latency_ms),
        "repeats_per_row": REPEATS_PER_ROW,
        "runtime": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
        },
        "latency_ms": {
            "median": round(statistics.median(latency_ms), 4),
            "p95": round(percentile_95, 4),
            "p99": round(percentile_99, 4),
        },
        "action_counts": action_counts,
        "limitations": [
            "Measures in-process rule selector only; excludes API, database, Gemma, and simulation time.",
            "The literature process-family field is passed as the routing goal; action counts are not accuracy labels.",
            "No expert-reviewed next-action labels exist in this source table, so decision accuracy is not measured.",
            "Rows from different process families are heterogeneous and are not treated as one scientific campaign.",
        ],
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
