"""Compare sentence-aware RAG chunk overlap on SciFact's five dev folds."""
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
REPORT = ROOT / "backend/reports/rag_scifact_chunk_overlap.json"
ARCHIVE_SHA256 = "11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be"
MAX_CHUNK_CHARS = 1000
OVERLAP_OPTIONS = (0, 200)


def _jsonl(archive: tarfile.TarFile, name: str) -> list[dict]:
    member = archive.getmember(name)
    stream = archive.extractfile(member)
    if stream is None:
        raise ValueError(f"SciFact archive member is unreadable: {name}")
    return [json.loads(line) for line in stream.read().decode("utf-8").splitlines() if line.strip()]


def _sentence_groups(sentences: list[str], overlap_chars: int) -> list[tuple[str, tuple[int, ...]]]:
    groups: list[tuple[str, tuple[int, ...]]] = []
    current: list[tuple[int, str]] = []
    current_chars = 0
    for sentence_index, raw_sentence in enumerate(sentences):
        sentence = str(raw_sentence).strip()
        if not sentence:
            continue
        if current and current_chars + 1 + len(sentence) > MAX_CHUNK_CHARS:
            groups.append((" ".join(text for _, text in current), tuple(index for index, _ in current)))
            if overlap_chars:
                overlap: list[tuple[int, str]] = []
                overlap_size = 0
                for entry in reversed(current):
                    if overlap and overlap_size + 1 + len(entry[1]) > overlap_chars:
                        break
                    overlap.append(entry)
                    overlap_size += len(entry[1]) + (1 if overlap else 0)
                current = list(reversed(overlap))
                current_chars = sum(len(text) for _, text in current) + max(0, len(current) - 1)
            else:
                current, current_chars = [], 0
        if current and current_chars + 1 + len(sentence) > MAX_CHUNK_CHARS:
            groups.append((" ".join(text for _, text in current), tuple(index for index, _ in current)))
            current, current_chars = [], 0
        current.append((sentence_index, sentence))
        current_chars += len(sentence) + (1 if len(current) > 1 else 0)
    if current:
        groups.append((" ".join(text for _, text in current), tuple(index for index, _ in current)))
    return groups


def _evaluate(corpus: list[dict], folds: list[list[dict]], overlap_chars: int) -> dict:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    provider = SQLiteFTSProvider()
    started = time.perf_counter()
    chunks_by_doc = {
        int(document["doc_id"]): _sentence_groups(document.get("abstract") or [], overlap_chars)
        for document in corpus
    }
    latency_ms: list[float] = []
    hits = {1: 0, 5: 0, 10: 0}
    reciprocal_ranks: list[float] = []
    positive_claims = 0
    all_claims = sum(len(fold) for fold in folds)
    indexed_chunks = 0
    unique_paper_counts: list[int] = []
    queries_with_duplicate_papers = 0
    try:
        with Session(engine) as db:
            topic = ResearchTopic(name=f"SciFact overlap {overlap_chars}")
            db.add(topic)
            db.flush()
            db.add_all(
                Paper(id=int(document["doc_id"]), title=document.get("title") or "Untitled abstract",
                      filename=f"scifact-{document['doc_id']}.jsonl", topic_id=topic.id)
                for document in corpus
            )
            db.flush()
            chunks: list[EvidenceChunk] = []
            for document in corpus:
                paper_id = int(document["doc_id"])
                for chunk_index, (chunk_text, _) in enumerate(chunks_by_doc[paper_id]):
                    chunks.append(EvidenceChunk(paper_id=paper_id, page=1, section="Abstract",
                                                text=chunk_text, chunk_index=chunk_index))
            db.add_all(chunks)
            db.flush()
            chunk_ids = {(chunk.paper_id, chunk.chunk_index): chunk.id for chunk in chunks}
            indexed_chunks = len(chunks)
            provider.ensure_index(db)
            db.commit()
            index_seconds = time.perf_counter() - started

            for fold in folds:
                for claim in fold:
                    gold_ids: set[int] = set()
                    for raw_doc_id, rationales in (claim.get("evidence") or {}).items():
                        doc_id = int(raw_doc_id)
                        for rationale in rationales:
                            for sentence_index in rationale.get("sentences", []):
                                for chunk_index, (_, indexes) in enumerate(chunks_by_doc.get(doc_id, [])):
                                    if sentence_index in indexes:
                                        gold_ids.add(chunk_ids[(doc_id, chunk_index)])
                    if not gold_ids:
                        continue
                    positive_claims += 1
                    query_started = time.perf_counter()
                    results = provider.search(db, claim["claim"], limit=10, topic_id=topic.id)
                    latency_ms.append((time.perf_counter() - query_started) * 1000)
                    ranked = [item["evidence_id"] for item in results]
                    unique_papers = len({item["paper_id"] for item in results})
                    unique_paper_counts.append(unique_papers)
                    queries_with_duplicate_papers += unique_papers < len(results)
                    rank = next((position for position, item in enumerate(ranked, 1) if item in gold_ids), None)
                    reciprocal_ranks.append(1 / rank if rank else 0.0)
                    for k in hits:
                        hits[k] += any(item in gold_ids for item in ranked[:k])
    finally:
        engine.dispose()

    if not positive_claims:
        raise ValueError("No evidence-positive claims were found in SciFact cross-validation folds.")
    ranked_latency = sorted(latency_ms)
    return {
        "overlap_characters": overlap_chars,
        "documents": len(corpus),
        "indexed_chunks": indexed_chunks,
        "fold_claims": all_claims,
        "evidence_positive_claims": positive_claims,
        "hit_rate": {f"hit_at_{k}": round(hits[k] / positive_claims, 6) for k in hits},
        "mrr_at_10": round(statistics.fmean(reciprocal_ranks), 6),
        "mean_unique_papers_in_top_10": round(statistics.fmean(unique_paper_counts), 3),
        "claims_with_duplicate_paper_chunks_in_top_10": queries_with_duplicate_papers,
        "query_latency_ms": {
            "median": round(statistics.median(latency_ms), 3),
            "p95": round(ranked_latency[math.ceil(0.95 * len(ranked_latency)) - 1], 3),
        },
        "index_seconds": round(index_seconds, 3),
    }


def main() -> None:
    if not ARCHIVE.is_file():
        raise FileNotFoundError(f"SciFact archive not found: {ARCHIVE}")
    archive_sha256 = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
    if archive_sha256 != ARCHIVE_SHA256:
        raise ValueError("SciFact archive checksum does not match the registered source file.")
    with tarfile.open(ARCHIVE, "r:gz") as archive:
        corpus = _jsonl(archive, "data/corpus.jsonl")
        folds = [
            _jsonl(archive, f"data/cross_validation/fold_{index}/claims_dev_{index}.jsonl")
            for index in range(1, 6)
        ]

    results = [_evaluate(corpus, folds, overlap) for overlap in OVERLAP_OPTIONS]
    report = {
        "dataset": "SciFact five-fold cross-validation dev claims with rationale sentence IDs",
        "dataset_archive_sha256": archive_sha256,
        "runtime": {"python": sys.version.split()[0], "platform": platform.platform(),
                    "sqlite": sqlite3.sqlite_version},
        "chunking": {
            "strategy": "Pack adjacent abstract sentences under 1,000 characters; optionally repeat trailing sentences in next chunk.",
            "max_chunk_characters": MAX_CHUNK_CHARS,
            "tested_overlaps_characters": list(OVERLAP_OPTIONS),
        },
        "results": results,
        "limitations": [
            "SciFact is biomedical text, not Korean or materials-process literature.",
            "Abstract sentence grouping approximates the app's PDF chunks but does not reproduce PDF layout or OCR extraction.",
            "The five folds are used to compare fixed overlap settings; no final external test or material-domain evaluation is included.",
            "Rationale-containing chunk recall does not measure entailment or citation precision.",
            "In-memory SQLite timings are not persistent database or end-to-end API latency.",
        ],
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
