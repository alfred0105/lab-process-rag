"""Diagnose evidence-sentence retrieval with sentence-aware 1,000-char chunks."""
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
REPORT = ROOT / "backend/reports/rag_scifact_sentence_chunks.json"
ARCHIVE_SHA256 = "11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be"
CHUNK_LIMIT = 1000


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
    with tarfile.open(ARCHIVE, "r:gz") as archive:
        corpus = _jsonl(archive, "data/corpus.jsonl")
        claims = _jsonl(archive, "data/claims_dev.jsonl")

    # SciFact rationale labels use abstract sentence indexes. Group adjacent sentences
    # below the app's 1,000-character chunk ceiling while retaining their source indexes.
    chunks_by_doc: dict[int, list[tuple[str, list[int]]]] = {}
    for document in corpus:
        groups: list[tuple[str, list[int]]] = []
        current_text = ""
        current_indexes: list[int] = []
        for sentence_index, raw_sentence in enumerate(document.get("abstract") or []):
            sentence = str(raw_sentence).strip()
            if current_text and len(current_text) + 1 + len(sentence) > CHUNK_LIMIT:
                groups.append((current_text, current_indexes))
                current_text, current_indexes = "", []
            current_text = (current_text + " " + sentence).strip()
            current_indexes.append(sentence_index)
        if current_text:
            groups.append((current_text, current_indexes))
        chunks_by_doc[int(document["doc_id"])] = groups

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    provider = SQLiteFTSProvider()
    hits = {1: 0, 5: 0, 10: 0}
    reciprocal_ranks: list[float] = []
    latency_ms: list[float] = []
    positive_claims = empty_results = chunk_count = 0
    started = time.perf_counter()
    try:
        with Session(engine) as db:
            topic = ResearchTopic(name="SciFact sentence-chunk diagnostic")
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
                for chunk_index, (text_value, _) in enumerate(chunks_by_doc[paper_id]):
                    chunks.append(EvidenceChunk(paper_id=paper_id, page=1, section="Abstract",
                                                text=text_value, chunk_index=chunk_index))
            db.add_all(chunks)
            db.flush()
            chunk_ids = {(chunk.paper_id, chunk.chunk_index): chunk.id for chunk in chunks}
            chunk_count = len(chunks)
            provider.ensure_index(db)
            db.commit()
            index_seconds = time.perf_counter() - started

            for claim in claims:
                gold_chunk_ids: set[int] = set()
                for raw_doc_id, rationales in (claim.get("evidence") or {}).items():
                    doc_id = int(raw_doc_id)
                    for rationale in rationales:
                        for sentence_index in rationale.get("sentences", []):
                            for chunk_index, (_, sentence_indexes) in enumerate(chunks_by_doc.get(doc_id, [])):
                                if sentence_index in sentence_indexes:
                                    gold_chunk_ids.add(chunk_ids[(doc_id, chunk_index)])
                if not gold_chunk_ids:
                    continue
                positive_claims += 1
                query_started = time.perf_counter()
                results = provider.search(db, claim["claim"], limit=10, topic_id=topic.id)
                latency_ms.append((time.perf_counter() - query_started) * 1000)
                empty_results += not results
                ranked_ids = [result["evidence_id"] for result in results]
                first_relevant_rank = next((rank for rank, item in enumerate(ranked_ids, 1)
                                            if item in gold_chunk_ids), None)
                reciprocal_ranks.append(1 / first_relevant_rank if first_relevant_rank else 0.0)
                for k in hits:
                    hits[k] += any(item in gold_chunk_ids for item in ranked_ids[:k])
    finally:
        engine.dispose()

    if not positive_claims:
        raise ValueError("No evidence-positive claims had sentence annotations.")
    ranked_latency = sorted(latency_ms)
    p95_index = math.ceil(0.95 * len(ranked_latency)) - 1
    report = {
        "dataset": "SciFact official development split; sentence-index rationale labels",
        "dataset_archive_sha256": archive_sha256,
        "runtime": {"python": sys.version.split()[0], "platform": platform.platform(),
                    "sqlite": sqlite3.sqlite_version},
        "corpus_documents": len(corpus),
        "evidence_chunks": chunk_count,
        "chunking": "Group adjacent abstract sentences up to 1,000 characters; preserve sentence indexes.",
        "evidence_positive_claims": positive_claims,
        "retrieval": {f"hit_rate_at_{k}": round(hits[k] / positive_claims, 6) for k in hits},
        "mrr_at_10": round(statistics.fmean(reciprocal_ranks), 6),
        "empty_result_claims": empty_results,
        "query_latency_ms": {"median": round(statistics.median(latency_ms), 3),
                             "p95": round(ranked_latency[p95_index], 3)},
        "corpus_load_and_index_seconds": round(index_seconds, 3),
        "limitations": [
            "Biomedical claim rewrites and abstracts are not materials-process evidence.",
            "This is a sentence-rationale diagnostic with a simulated chunk grouping, not PDF ingestion parity.",
            "A hit means a retrieved chunk contains an annotated rationale sentence; sentence entailment is not rescored.",
            "The SciFact dev split was used for evaluation; this is not a final untouched test.",
            "In-memory SQLite latency is not persistent DB or end-to-end API latency.",
        ],
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
