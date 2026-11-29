"""선택형 Qwen 런타임의 실제 체크포인트·캐시·구조화 생성 연결 스모크.

기본 API/pytest와 분리된 선택형 검증이다. 프롬프트와 인용 ID는 합성
소프트웨어 픽스처이며 실험 기록이나 과학 근거로 취급하지 않는다.
"""
from __future__ import annotations

import json
import resource
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import torch

from app.services.phase6_hybrid import SharedTransformerBackbone, explanation_schema


load_started = time.perf_counter()
backbone = SharedTransformerBackbone()
checkpoint_load_ms = (time.perf_counter() - load_started) * 1000
prompt = '{"synthetic_runtime_smoke":true,"process":"hydrothermal"}'
encoded = backbone.format_tokens(prompt, user_request="Return one short safe next step.")

# 동일한 로컬 체크포인트를 사용해 Transformer API 변경이 모델 호출까지 이어지는지 확인한다.
with torch.inference_mode():
    forward = backbone.forward_to_exits(
        encoded["input_ids"], encoded.get("attention_mask"),
        use_cache=False, capture_layers=[backbone.layer_count],
    )
assert forward["executed_layers"] == backbone.layer_count
assert forward["hidden_by_layer"][backbone.layer_count].shape[-1] == backbone.hidden_size

# 짧은 준비 생성 후 동일한 저장 프롬프트로 3회 측정해 짧은 cold-run 편차를 줄인다.
backbone.generate_from_full_cache(encoded, max_new_tokens=8)
decode_samples = []
for _ in range(3):
    text, token_count, elapsed_ms, kv_bytes = backbone.generate_from_full_cache(encoded, max_new_tokens=64)
    assert token_count > 0 and text
    decode_samples.append({
        "tokens": token_count,
        "elapsed_ms": elapsed_ms,
        "effective_tokens_per_second_including_prefill": token_count / (elapsed_ms / 1000),
        "kv_cache_bytes": kv_bytes,
    })

# 인용 표식은 스키마 파이프라인 확인용 가짜 ID일 뿐, 논문 citation이 아니다.
schema = explanation_schema(expected_action="ABSTAIN", allowed_citations={"smoke:test-fixture"})
structured_text, structured_tokens, structured_ms, structured_kv = (
    backbone.generate_structured_from_full_prefill(encoded, schema=schema, max_new_tokens=96)
)
parsed = json.loads(structured_text)
assert parsed["final_safe_action"] == "ABSTAIN"
assert set(parsed["citations"]).issubset({"smoke:test-fixture"})
peak_rss_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
if sys.platform != "darwin":
    peak_rss_bytes *= 1024

print(json.dumps({
    "model": backbone.metadata(),
    "checkpoint_load_ms": round(checkpoint_load_ms, 2),
    "forward_layers": forward["executed_layers"],
    "decode_samples": decode_samples,
    "median_effective_tokens_per_second_including_prefill": round(
        sorted(item["effective_tokens_per_second_including_prefill"] for item in decode_samples)[1], 2,
    ),
    "structured_generation_tokens": structured_tokens,
    "structured_generation_elapsed_ms": round(structured_ms, 2),
    "structured_generation_kv_cache_bytes": structured_kv,
    "structured_schema_valid": True,
    "peak_process_rss_bytes": peak_rss_bytes,
    "measured_at_unix": time.time(),
    "scientific_validation": False,
}, ensure_ascii=False, indent=2))
