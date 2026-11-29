"""Repeat a non-persistent Gemma coating-map check and save latency/provenance evidence."""
from __future__ import annotations

import json
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.llm import AISettings, COATING_PREFILL_INSTRUCTION, _parse_json_response
from app.services.simulation.coating_prefill import apply_gemma_coating_map


settings = AISettings.from_environment()
if not settings.enabled or not settings.ollama_model:
    raise SystemExit("Local Ollama provider/model is not configured.")

record = {
    "code": "BENCH-PREFILL-01",
    "materials": [
        {"name": "Ethanol", "amount": "20", "unit": "mL", "role": "solvent"},
        {"name": "Zinc acetate dihydrate", "amount": "0.2223", "unit": "g", "role": "precursor"},
        {"name": "MEA", "amount": "36", "unit": "μL", "role": "complexing_agent"},
    ],
    "steps": [
        {"name": "Substrate preparation", "variables": [
            {"name": "Substrate length", "value": "25", "unit": "mm"},
            {"name": "Substrate width", "value": "25", "unit": "mm"},
        ]},
        {"name": "Spin coating", "variables": [
            {"name": "Dispensed solution volume", "value": "50", "unit": "μL"},
            {"name": "Solution density", "value": "0.90", "unit": "g/mL"},
            {"name": "Dynamic viscosity", "value": "2.0", "unit": "mPa·s"},
            {"name": "Nonvolatile volume fraction", "value": "4", "unit": "%"},
            {"name": "Coating cycles", "value": "5", "unit": "cycles"},
            {"name": "Stage 1 RPM", "value": "500", "unit": "rpm"},
            {"name": "Stage 1 duration", "value": "5", "unit": "s"},
            {"name": "Stage 2 RPM", "value": "3000", "unit": "rpm"},
            {"name": "Stage 2 duration", "value": "30", "unit": "s"},
        ]},
        {"name": "Drying", "variables": [
            {"name": "Drying temperature", "value": "130", "unit": "°C"},
            {"name": "Drying duration", "value": "5", "unit": "min"},
        ]},
    ],
}
field_count = len(record["materials"]) + sum(len(step["variables"]) for step in record["steps"])
output_budget = min(settings.output_tokens, max(384, 128 + 24 * field_count))
payload = {
    "model": settings.ollama_model,
    "messages": [
        {"role": "system", "content": COATING_PREFILL_INSTRUCTION},
        {"role": "user", "content": json.dumps(record, ensure_ascii=False)},
    ],
    "stream": False,
    "think": False,
    "keep_alive": settings.keep_alive,
    "options": {"num_ctx": settings.context_tokens, "num_predict": output_budget},
}

trials = []
for index in range(3):
    started = time.perf_counter()
    response = httpx.post(f"{settings.ollama_base_url}/api/chat", json=payload,
                          timeout=settings.request_timeout_seconds)
    response.raise_for_status()
    body = response.json()
    wall_seconds = time.perf_counter() - started
    mapping = _parse_json_response(body.get("message", {}).get("content", ""))
    mapped = apply_gemma_coating_map(record, mapping)
    inputs = mapped["simulation_inputs"]
    exact = {
        "substrate_length_mm": inputs.get("substrate_length_mm") == 25,
        "substrate_width_mm": inputs.get("substrate_width_mm") == 25,
        "dispensed_volume_ml": inputs.get("dispensed_volume_ml") == 0.05,
        "nonvolatile_volume_fraction": inputs.get("nonvolatile_volume_fraction") == 0.04,
        "cycles": inputs.get("coating_cycles") == 5,
        "two_spin_stages": inputs.get("spin_program") == [
            {"rpm": 500.0, "duration_s": 5.0, "source_step_index": 1, "stage_index": 0},
            {"rpm": 3000.0, "duration_s": 30.0, "source_step_index": 1, "stage_index": 1},
        ],
        "drying_temperature_c": inputs.get("drying_temperature_c") == 130.0,
        "drying_duration_s": inputs.get("drying_duration_s") == 300.0,
    }
    exact_count = int(body.get("eval_count", 0))
    eval_duration = int(body.get("eval_duration", 0))
    trials.append({
        "trial": index + 1,
        "prompt_tokens": body.get("prompt_eval_count"),
        "output_tokens": exact_count,
        "generation_tokens_per_second": exact_count / (eval_duration / 1e9) if eval_duration else None,
        "request_wall_seconds": round(wall_seconds, 4),
        "done_reason": body.get("done_reason"),
        "exact_record_checks": exact,
        "returned_bindings": mapping.get("bindings", []),
        "returned_material_roles": mapping.get("material_roles", []),
        "rejected_bindings": len(mapped["rejected_mappings"]),
        "missing_fields": sorted(item["field"] for item in mapped["missing_inputs"]),
        "screening_property_model_status": (mapped["property_estimate"] or {}).get("status"),
    })

report = {
    "measured_at_utc": datetime.now(timezone.utc).isoformat(),
    "scope": "Three warm repetitions on one synthetic saved-record-shaped input; no database write.",
    "model": settings.ollama_model,
    "context_tokens": settings.context_tokens,
    "output_token_limit": output_budget,
    "max_concurrent_requests": settings.max_concurrent_requests,
    "host_memory_bytes": int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()),
    "ollama_ps_snapshot": subprocess.run(["ollama", "ps"], capture_output=True, text=True, check=False).stdout.strip(),
    "summary": {
        "median_output_tokens": statistics.median(item["output_tokens"] for item in trials),
        "median_generation_tokens_per_second": round(statistics.median(item["generation_tokens_per_second"] for item in trials if item["generation_tokens_per_second"]), 2),
        "median_request_wall_seconds": round(statistics.median(item["request_wall_seconds"] for item in trials), 4),
        "all_record_checks_exact": all(all(item["exact_record_checks"].values()) for item in trials),
    },
    "limitations": [
        "Repeated generations of one synthetic recipe are a prompt/runtime regression check, not an independent scientific accuracy benchmark.",
        "Density and viscosity are thermo mixture-rule screening estimates with zinc-acetate ionic and complexation effects excluded; exact_record_checks do not validate these estimates.",
        "Ollama residency is not peak process RSS or total operating-system memory pressure.",
    ],
    "trials": trials,
}
destination = Path(__file__).resolve().parents[1] / "reports" / "gemma_prefill_repeat_2026-11-29.json"
destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
