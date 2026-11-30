"""Measure paper-level retrieval recall on SciFact's held-out dev claims."""
from __future__ import annotations

import hashlib
import json
import math
import platform
import sqlite3
import statistics
import sys
import tarfile
import time
from pathlib import Path

from app.db.database import Base
from app.db.models import EvidenceChunk, Paper, ResearchTopic
from app.services.retrieval.provider import SQLiteFTSProvider
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[2]
ARCHIVE = ROOT / "data/validation/evidence/scifact/data.tar.gz"
REPORT = ROOT / "backend/reports/rag_scifact_retrieval.json"
ARCHIVE_SHA256 = "11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be"


def _jsonl(archive: tarfile.TarFile, name: str) -> list[dict]:
    member = archive.getmember(name)
    stream = archive.extractfile(member)
    if stream is None:
        raise ValueError(f"SciFact archive member is unreadable: {name}")
    return [json.loads(line) for line in stream.read().decode("utf-8").splitlines() if line.strip()]


def main() -> None:
    if not ARCHIVE.is_file():
        raise FileNotFoundError(f"SciFact archive not found: {ARCHIVE}")
    archive_sha256 = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
    if archive_sha256 != ARCHIVE_SHA256:
        raise ValueError("SciFact archive checksum does not match the registered source file.")

    started = time.perf_counter()
    with tarfile.open(ARCHIVE, "r:gz") as archive:
        corpus = _jsonl(archive, "data/corpus.jsonl")
        claims = _jsonl(archive, "data/claims_dev.jsonl")

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    provider = SQLiteFTSProvider()
    latencies_ms: list[float] = []
    hits = {1: 0, 5: 0, 10: 0}
    reciprocal_ranks: list[float] = []
    positive_claims = 0
    empty_result_count = 0
    support_claims = 0
    contradict_claims = 0
    no_evidence_claims = 0
    fts_rows = portable_rows = 0
    index_seconds = 0.0

    try:
        with Session(engine) as db:
            topic = ResearchTopic(name="SciFact held-out retrieval evaluation")
            db.add(topic)
            db.flush()
            provider.ensure_index(db)
            for document in corpus:
                sentences = document.get("abstract") or []
                paper_id = int(document["doc_id"])
                paper = Paper(id=paper_id, title=document.get("title") or "Untitled abstract",
                              filename=f"scifact-{paper_id}.jsonl", topic_id=topic.id)
                db.add(paper)
                db.add(EvidenceChunk(id=paper_id, paper_id=paper_id, page=1, section="Abstract",
                                     text=" ".join(str(sentence) for sentence in sentences), chunk_index=0))
            db.commit()
            index_seconds = time.perf_counter() - started

            for claim in claims:
                gold = {int(doc_id) for doc_id in (claim.get("evidence") or {})}
                labels = {entry.get("label") for rationales in (claim.get("evidence") or {}).values()
                          for entry in rationales}
                if not gold:
                    no_evidence_claims += 1
                    continue
                positive_claims += 1
                support_claims += "SUPPORT" in labels
                contradict_claims += "CONTRADICT" in labels
                query_started = time.perf_counter()
                results = provider.search(db, claim["claim"], limit=10, topic_id=topic.id)
                latencies_ms.append((time.perf_counter() - query_started) * 1000)
                empty_result_count += not results
                fts_rows += sum(item["retrieved_via"] == "full text" for item in results)
                portable_rows += sum(item["retrieved_via"] == "portable full text" for item in results)
                ranked_docs = [item["paper_id"] for item in results]
                first_relevant_rank = next((rank for rank, doc_id in enumerate(ranked_docs, 1)
                                            if doc_id in gold), None)
                reciprocal_ranks.append(1 / first_relevant_rank if first_relevant_rank else 0.0)
                for k in hits:
                    hits[k] += any(doc_id in gold for doc_id in ranked_docs[:k])

    finally:
        engine.dispose()

    denominator = max(positive_claims, 1)
    report = {
        "dataset": "SciFact official development split (gold evidence available)",
        "dataset_archive_sha256": archive_sha256,
        "runtime": {"python": sys.version.split()[0], "platform": platform.platform(),
                    "sqlite": sqlite3.sqlite_version},
        "corpus_documents": len(corpus),
        "evaluated_claims": len(claims),
        "evidence_positive_claims": positive_claims,
        "no_evidence_claims_excluded_from_recall": no_evidence_claims,
        "support_claims_with_evidence": support_claims,
        "contradict_claims_with_evidence": contradict_claims,
        "retrieval": {f"hit_rate_at_{k}": round(hits[k] / denominator, 6) for k in hits},
        "mrr_at_10": round(statistics.fmean(reciprocal_ranks), 6) if reciprocal_ranks else None,
        "empty_result_claims": empty_result_count,
        "ranked_rows_by_path": {"fts_full_text": fts_rows, "portable_like_fallback": portable_rows},
        "query_latency_ms": {
            "median": round(statistics.median(latencies_ms), 3) if latencies_ms else None,
            "p95": round(sorted(latencies_ms)[math.ceil(0.95 * len(latencies_ms)) - 1], 3) if latencies_ms else None,
        },
        "corpus_load_and_index_seconds": round(index_seconds, 3),
        "limitations": [
            "Biomedical abstracts and claim rewrites; not materials-process domain accuracy.",
            "Document-level evidence recall only; annotated sentence rationale precision is not evaluated.",
            "This run measures SQLite FTS/summary-provider behavior, not Gemma answer correctness or citation entailment.",
            "Local in-memory SQLite timings are not production or persistent-database latency guarantees.",
        ],
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
