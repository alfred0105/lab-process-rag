"""Evaluate SQLite FTS against RECIPER paper-level retrieval labels.

The upstream dataset is kept outside Git; only aggregate metrics are saved.
"""
from __future__ import annotations

import hashlib
import json
import math
import platform
import sqlite3
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import EvidenceChunk, Paper, ResearchTopic
from app.services.retrieval.provider import SQLiteFTSProvider

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = ROOT / "data/validation/downloads/reciper-upstream"
DATA_DIR = UPSTREAM / "data/rag_database"
CORPUS_PATH = DATA_DIR / "rag_database.json"
QA_PATH = DATA_DIR / "qa_dataset.jsonl"
REPORT_PATH = ROOT / "backend/reports/rag_reciper_retrieval.json"
PINNED_COMMIT = "61b25bdf6a675c83ba8246a96971eaec02f84e3c"
TOP_K = (1, 5, 10)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _recipe_text(recipe: Any) -> str:
    if isinstance(recipe, str):
        return recipe.strip()
    if not isinstance(recipe, dict):
        return ""
    direct = str(recipe.get("text") or recipe.get("recipe") or "").strip()
    if direct:
        return direct
    fields = [f"{label}: {recipe[key]}" for key, label in
              (("material_name", "Material"), ("synthesis_method", "Method")) if recipe.get(key)]
    fields.extend(str(step["description"]).strip() for step in recipe.get("steps", [])
                  if isinstance(step, dict) and step.get("description"))
    if recipe.get("key_points"):
        fields.append(f"Key points: {recipe['key_points']}")
    return " ".join(fields)


def _documents(corpus: list[dict[str, Any]], stream: str) -> list[tuple[str, str, str]]:
    # 원본 논문 필드에서 검색 후보 문단/레시피를 분리해, 한 스트림의 텍스트가
    # 다른 스트림 결과를 오염시키지 않도록 독립된 임시 색인 입력을 만든다.
    rows = []
    for paper in corpus:
        paper_id = str(paper["paper_id"])
        if stream in {"paragraph", "combined"}:
            for section in paper.get("sections", []):
                heading = str(section.get("heading") or "Section")
                for paragraph in section.get("paragraphs_with_entities", []):
                    text = paragraph.get("text", "") if isinstance(paragraph, dict) else ""
                    if str(text).strip():
                        rows.append((paper_id, heading, str(text).strip()))
        if stream in {"recipe", "combined"}:
            for recipe in paper.get("recipes", []):
                text = _recipe_text(recipe)
                if text:
                    rows.append((paper_id, "Recipe", text))
    return rows


def _evaluate(qa_rows: list[dict[str, Any]], rankings: list[list[str]]) -> dict[str, Any]:
    hits = {k: 0 for k in TOP_K}
    reciprocal_ranks = []
    grouped: dict[str, list[int | None]] = defaultdict(list)
    for row, ranking in zip(qa_rows, rankings, strict=True):
        rank = next((i for i, paper_id in enumerate(ranking, 1)
                     if paper_id == str(row["paper_id"])), None)
        reciprocal_ranks.append(1 / rank if rank else 0.0)
        for k in TOP_K:
            hits[k] += rank is not None and rank <= k
        grouped[str(row.get("topic") or "unspecified")].append(rank)
    return {
        "paper_hit_rate": {f"at_{k}": round(hits[k] / len(qa_rows), 6) for k in TOP_K},
        "paper_mrr": round(statistics.fmean(reciprocal_ranks), 6),
        "by_upstream_topic": {
            topic: {"questions": len(ranks),
                    "hit_rate_at_5": round(sum(r is not None and r <= 5 for r in ranks) / len(ranks), 4),
                    "mrr": round(statistics.fmean(1 / r if r else 0 for r in ranks), 4)}
            for topic, ranks in sorted(grouped.items())
        },
    }


def _run_stream(stream: str, corpus: list[dict[str, Any]], qa_rows: list[dict[str, Any]],
                paper_ids: dict[str, int]) -> dict[str, Any]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    provider = SQLiteFTSProvider()
    # SQL 모델은 정수 PK를 쓰므로, 평가 시에는 upstream의 논문 식별자로 되돌린다.
    source_ids = {database_id: source_id for source_id, database_id in paper_ids.items()}
    documents = _documents(corpus, stream)
    latencies = []
    started = time.perf_counter()
    try:
        with Session(engine) as db:
            topic = ResearchTopic(name=f"RECIPER {stream} retrieval evaluation")
            db.add(topic)
            db.flush()
            provider.ensure_index(db)
            db.add_all(Paper(id=paper_ids[str(p["paper_id"])], title=str(p.get("title") or "Untitled"),
                             filename=f"reciper-{paper_ids[str(p['paper_id'])]}.txt", topic_id=topic.id)
                         for p in corpus)
            db.flush()
            db.add_all(EvidenceChunk(paper_id=paper_ids[paper_id], page=1, section=section,
                                     text=text, chunk_index=i)
                       for i, (paper_id, section, text) in enumerate(documents, 1))
            db.commit()
            build_seconds = time.perf_counter() - started
            rankings = []
            for row in qa_rows:
                query_started = time.perf_counter()
                results = provider.search(db, str(row["question"]), limit=100, topic_id=topic.id)
                latencies.append((time.perf_counter() - query_started) * 1000)
                ranking = list(dict.fromkeys(source_ids[int(item["paper_id"])] for item in results))
                rankings.append(ranking)
        sorted_latencies = sorted(latencies)
        return {"indexed_chunks": len(documents), "index_build_seconds": round(build_seconds, 3),
                **_evaluate(qa_rows, rankings),
                "query_latency_ms": {"median": round(statistics.median(latencies), 3),
                                     "p95": round(sorted_latencies[math.ceil(.95 * len(latencies)) - 1], 3)}}
    finally:
        engine.dispose()


def main() -> None:
    if not CORPUS_PATH.is_file() or not QA_PATH.is_file():
        raise FileNotFoundError(f"Clone the RECIPER data at the pinned commit into {UPSTREAM}.")
    commit = subprocess.check_output(["git", "-C", str(UPSTREAM), "rev-parse", "HEAD"], text=True).strip()
    if commit != PINNED_COMMIT:
        raise ValueError(f"RECIPER checkout {commit} differs from pinned commit {PINNED_COMMIT}.")
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    qa_rows = [json.loads(line) for line in QA_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    upstream_ids = [str(p.get("paper_id", "")) for p in corpus]
    corpus_ids = set(upstream_ids)
    gold_ids = [str(row.get("paper_id", "")) for row in qa_rows]
    if len(set(upstream_ids)) != len(upstream_ids) or "" in corpus_ids:
        raise ValueError("Corpus paper IDs must be present and unique.")
    if not set(gold_ids).issubset(corpus_ids) or any(not str(r.get("question", "")).strip() for r in qa_rows):
        raise ValueError("QA rows have missing questions or gold paper IDs outside the corpus.")
    if len({r["question"] for r in qa_rows}) != len(qa_rows):
        raise ValueError("QA questions contain duplicates.")

    paper_ids = {paper_id: i for i, paper_id in enumerate(upstream_ids, 1)}
    streams = {name: _run_stream(name, corpus, qa_rows, paper_ids)
               for name in ("paragraph", "recipe", "combined")}
    report = {
        "benchmark": "RECIPER paper-level retrieval using Lab Process RAG SQLiteFTSProvider",
        "source_repository": "https://github.com/ReaganWu/RECIPER", "source_commit": commit,
        "source_license": "repository MIT; underlying publication reuse terms vary",
        "source_data_sha256": {"rag_database.json": _sha256(CORPUS_PATH),
                               "qa_dataset.jsonl": _sha256(QA_PATH)},
        "runtime": {"python": sys.version.split()[0], "platform": platform.platform(),
                    "sqlite": sqlite3.sqlite_version},
        "corpus_papers": len(corpus),
        "paragraph_sections": sum(len(p.get("sections", [])) for p in corpus),
        "paragraph_count": sum(len(s.get("paragraphs_with_entities", []))
                                for p in corpus for s in p.get("sections", [])),
        "recipe_count": sum(len(p.get("recipes", [])) for p in corpus),
        "qa_rows": len(qa_rows), "gold_paper_missing_count": len(set(gold_ids) - corpus_ids),
        "streams": streams,
        "limitations": [
            "English broad materials-science collection; Korean and lab-specific accuracy are untested.",
            "Gold labels identify a source paper, not exact supporting paragraphs or every valid paper.",
            "Recall is computed after paper-ID deduplication of the app's top-100 chunks.",
            "This does not measure Gemma factuality, evidence entailment, JEV decision quality, or causality.",
            "In-memory SQLite latency is not a persistent-database SLA.",
            "Underlying source-paper licenses vary; raw RECIPER files are not copied into this repository.",
        ],
    }
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
