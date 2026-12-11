"""고정된 실험 선택 평가셋을 Gemma 런타임에서 평가하며 학습에는 쓰지 않는다.

평가용 데이터의 금지 조건을 지키기 위해 응답 생성이 끝난 뒤 정답으로 점수만
계산하고, 프롬프트나 개별 답변은 결과 파일에 저장하지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from urllib.request import Request, urlopen

DATASET_REVISION = "c6d56dd2e929e27a261cfe712ceac3db98b46ca8"
DATASET_BASE = (
    "https://huggingface.co/datasets/GenData-Research/experiment-selection/"
    f"resolve/{DATASET_REVISION}/data/prompts.jsonl"
)
OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
MODEL = "gemma4:12b"
ARM = "successes_failures_shown"


with urlopen(DATASET_BASE, timeout=60) as response:
    dataset_bytes = response.read()
prompts = [json.loads(line) for line in dataset_bytes.decode("utf-8").splitlines() if line]
selected = [row for row in prompts if row["arm"] == ARM]

answers: list[dict] = []
latencies: list[float] = []
token_counts: list[int] = []
valid_outputs = 0
for row in selected:
    request_body = json.dumps(
        {
            "model": MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": row["prompt"]
                    + '\n\nAnswer with exactly one label: "run" or "don\'t run".',
                }
            ],
            "stream": False,
            "think": False,
            "keep_alive": 0,
            "options": {"temperature": 0, "num_predict": 32},
        }
    ).encode("utf-8")
    request = Request(
        OLLAMA_URL, data=request_body, headers={"Content-Type": "application/json"}
    )
    started = time.perf_counter()
    with urlopen(request, timeout=300) as response:
        result = json.load(response)
    latencies.append(time.perf_counter() - started)
    token_counts.append(int(result.get("eval_count") or 0))
    content = result.get("message", {}).get("content", "").strip().casefold()
    # 선택지 둘을 모두 언급하거나 부가 설명을 붙인 응답은 정답으로 세지 않는다.
    prediction = content if content in {"run", "don't run"} else "INVALID"
    valid_outputs += prediction != "INVALID"
    # 응답 생성이 끝난 뒤에만 정답 라벨을 읽어 평가하며, 추론 입력에 포함하지 않는다.
    answers.append(
        {
            "task_name": row["task_name"],
            "asks_about": row["asks_about"],
            "expected": row["answer"],
            "predicted": prediction,
        }
    )

labels = ("run", "don't run")
confusion = {
    expected: {
        predicted: sum(
            item["expected"] == expected and item["predicted"] == predicted
            for item in answers
        )
        for predicted in (*labels, "INVALID")
    }
    for expected in labels
}
counts = Counter(item["expected"] == item["predicted"] for item in answers)
per_class_recall = {
    expected: confusion[expected][expected] / sum(confusion[expected].values())
    for expected in labels
}
ordered = sorted(latencies)
report = {
    "benchmark": "GenData-Research/experiment-selection v2.0",
    "dataset_revision": DATASET_REVISION,
    "prompts_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
    "use": "held-out evaluation only; not training or calibration",
    "model": MODEL,
    "runtime": "Ollama; local MLX runner; thinking disabled; temperature 0",
    "arm": ARM,
    "task_count": len({item["task_name"] for item in answers}),
    "prompt_count": len(answers),
    "correct": counts[True],
    "accuracy": counts[True] / len(answers) if answers else None,
    "balanced_accuracy": sum(per_class_recall.values()) / len(labels) if answers else None,
    "per_class_recall": per_class_recall,
    "confusion_expected_by_predicted": confusion,
    "valid_output_count": valid_outputs,
    "median_wall_seconds": ordered[len(ordered) // 2] if ordered else None,
    "p95_wall_seconds": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))] if ordered else None,
    "total_wall_seconds": sum(latencies),
    "output_tokens_per_second_weighted": sum(token_counts) / sum(latencies) if latencies else None,
    "limitations": [
        "Battery-only held-out prediction benchmark; not a general lab tool-selection gold set.",
        "37 thesis pairs are too few to reliably rank models of similar strength.",
        "This evaluates base Gemma selection predictions, not a trained Gemma-backed JEV head.",
        "Prompt records and answer labels were not written to the report.",
    ],
}
print(json.dumps(report, ensure_ascii=False, indent=2))
