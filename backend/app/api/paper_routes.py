"""Paper library, PDF provenance, and evidence search API routes."""

import hashlib
import json
import os
import uuid
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.db.database import DATA_ROOT, get_db
from app.db.models import (
    EvidenceChunk,
    Paper,
    PaperStructuredAnalysis,
    PaperSummary,
    ResearchTopic,
)
from app.db.time import utc_now_naive
from app.services.artifacts import read_verified_artifact
from app.services.ingestion.paper_metadata import extract_paper_metadata, normalize_doi
from app.services.ingestion.pdf import MAX_PDF_SIZE_BYTES, ingest_pdf
from app.services.llm import (
    AISettings,
    LLMUnavailable,
    configured_provider,
    inference_semaphore,
)
from app.services.paper_analysis.structured import select_evidence, validate_analysis
from app.services.retrieval.provider import SQLiteFTSProvider

router = APIRouter()
retrieval = SQLiteFTSProvider()

PAPER_ORIGINALS_ROOT = DATA_ROOT / "papers" / "originals"


def _save_paper_original(payload: bytes) -> tuple[str, str]:
    PAPER_ORIGINALS_ROOT.mkdir(parents=True, exist_ok=True)
    storage_key = f"papers/originals/{uuid.uuid4().hex}.pdf"
    destination = (DATA_ROOT / storage_key).resolve()
    if PAPER_ORIGINALS_ROOT.resolve() not in destination.parents:
        raise ValueError("Paper storage path is outside the configured data directory")
    temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return storage_key, hashlib.sha256(payload).hexdigest()


def _read_paper_original(paper: Paper) -> bytes:
    if (
        not paper.original_storage_key
        or not paper.original_sha256
        or paper.original_size_bytes is None
    ):
        raise FileNotFoundError("Original PDF is unavailable for this paper")
    relative = Path(paper.original_storage_key)
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or relative.suffix.lower() != ".pdf"
    ):
        raise ValueError("Stored paper path is invalid")
    path = DATA_ROOT / relative
    manifest = {
        "path": relative.as_posix(),
        "sha256": paper.original_sha256,
        "size_bytes": paper.original_size_bytes,
    }
    return read_verified_artifact(path=path, root=DATA_ROOT, manifest=manifest)


@router.post("/papers/metadata-preview")
def preview_paper_metadata(file: UploadFile = File(...)):
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(400, "PDF files only")
    try:
        payload = file.file.read(MAX_PDF_SIZE_BYTES + 1)
        if len(payload) > MAX_PDF_SIZE_BYTES:
            raise HTTPException(413, "PDF exceeds the 50 MB upload limit")
        return extract_paper_metadata(payload, filename)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, f"Unable to inspect PDF: {exc}") from exc


@router.post("/papers")
def upload_paper(
    file: UploadFile = File(...),
    topic_id: int = Form(...),
    title: str | None = Form(None),
    authors: str | None = Form(None),
    year: str | None = Form(None),
    doi: str | None = Form(None),
    abstract: str | None = Form(None),
    metadata_sources: str | None = Form(None),
    metadata_reviewed: bool = Form(False),
    db: Session = Depends(get_db),
):
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(400, "PDF files only")
    if not db.get(ResearchTopic, topic_id):
        raise HTTPException(404, "Research topic not found")
    original_path = None
    committed = False
    try:
        payload = file.file.read(MAX_PDF_SIZE_BYTES + 1)
        if len(payload) > MAX_PDF_SIZE_BYTES:
            raise HTTPException(413, "PDF exceeds the 50 MB upload limit")
        extracted = (
            {}
            if metadata_reviewed
            else extract_paper_metadata(payload, filename)
            if not title or not doi or not abstract or not authors
            else {}
        )
        if metadata_reviewed and not (title and title.strip()):
            raise HTTPException(422, "A reviewed paper title is required.")
        effective_title = (
            title.strip() if title and title.strip() else extracted.get("title")
        )
        effective_authors = (
            (authors or "").strip()
            if metadata_reviewed
            else (authors or "").strip() or extracted.get("authors", "")
        )
        try:
            parsed_year = int(year) if year and year.strip() else None
        except ValueError as exc:
            raise HTTPException(
                422, "Publication year must be a whole number."
            ) from exc
        if parsed_year is not None and not 1500 <= parsed_year <= 2100:
            raise HTTPException(422, "Publication year must be between 1500 and 2100.")
        effective_year = (
            parsed_year
            if metadata_reviewed or parsed_year is not None
            else extracted.get("year")
        )
        normalized_doi = normalize_doi(doi)
        if doi and doi.strip() and not normalized_doi:
            raise HTTPException(
                422, "DOI format is not recognized. Correct it or clear the field."
            )
        effective_doi = (
            (normalized_doi if doi and doi.strip() else None)
            if metadata_reviewed
            else normalized_doi or extracted.get("doi")
        )
        effective_abstract = (
            ((abstract or "").strip() or None)
            if metadata_reviewed
            else (abstract or "").strip() or extracted.get("abstract")
        )
        try:
            submitted_sources = json.loads(metadata_sources) if metadata_sources else {}
        except (json.JSONDecodeError, TypeError):
            submitted_sources = {}
        if not isinstance(submitted_sources, dict):
            submitted_sources = {}
        effective_sources = {
            **extracted.get("metadata_sources", {}),
            **submitted_sources,
        }
        if not metadata_sources:
            for field, value in (
                ("title", title),
                ("authors", authors),
                ("year", year),
                ("doi", doi),
                ("abstract", abstract),
            ):
                if value is not None and str(value).strip():
                    effective_sources[field] = "user_edited"
        storage_key, original_digest = _save_paper_original(payload)
        original_path = DATA_ROOT / storage_key
        p = ingest_pdf(
            db,
            payload,
            filename,
            effective_title,
            effective_authors,
            effective_year,
            effective_doi,
            effective_abstract,
            effective_sources,
        )
        p.original_storage_key = storage_key
        p.original_sha256 = original_digest
        p.original_size_bytes = len(payload)
        p.topic_id = topic_id
        db.flush()
        chunks = (
            db.query(EvidenceChunk)
            .filter_by(paper_id=p.id)
            .order_by(EvidenceChunk.chunk_index)
            .all()
        )
        # One compact catalog summary points back to exact source chunks. Full text
        # is retrieved only after this summary helps identify a relevant paper.
        sample = chunks[:8] + (chunks[-4:] if len(chunks) > 8 else [])
        source = [
            {"evidence_id": c.id, "page": c.page, "section": c.section, "text": c.text}
            for c in sample
        ]
        summary_text = (
            " ".join(c.text for c in chunks[:3])[:1200]
            or "No extractable text was found in this PDF."
        )
        topics = []
        method = "extractive"
        source_ids = [c.id for c in chunks[:3]]
        try:
            provider = configured_provider(AISettings.from_environment())
        except ValueError:
            provider = None
        semaphore = inference_semaphore()
        if provider is not None and source and semaphore.acquire(timeout=2.0):
            try:
                generated = provider.summarize_paper(p.title, source)
                allowed = {item["evidence_id"] for item in source}
                generated_ids = set(generated["evidence_ids"])
                if (
                    generated["summary"].strip()
                    and generated_ids
                    and generated_ids.issubset(allowed)
                ):
                    summary_text = generated["summary"].strip()[:4000]
                    topics = [
                        str(topic)[:100]
                        for topic in generated["topics"][:12]
                        if str(topic).strip()
                    ]
                    source_ids = sorted(generated_ids)
                    method = "gemma_excerpt"
            except Exception:
                pass
            finally:
                semaphore.release()
        db.add(
            PaperSummary(
                paper_id=p.id,
                summary=summary_text,
                topics=topics,
                source_chunk_ids=source_ids,
                method=method,
            )
        )
        db.commit()
        committed = True
        retrieval._fts_ready = False
    except HTTPException:
        db.rollback()
        if original_path and not committed:
            original_path.unlink(missing_ok=True)
        raise
    except Exception as exc:
        db.rollback()
        if original_path and not committed:
            original_path.unlink(missing_ok=True)
        raise HTTPException(400, f"Unable to parse PDF: {exc}") from exc
    return {
        "id": p.id,
        "title": p.title,
        "authors": p.authors,
        "year": p.year,
        "doi": p.doi,
        "abstract": p.abstract,
        "metadata_sources": p.metadata_sources,
        "filename": p.filename,
        "pages": len({c.page for c in chunks}),
        "chunks": len(chunks),
        "summary": summary_text,
        "summary_method": method,
        "topics": topics,
    }


@router.get("/papers")
def papers(topic_id: int, db: Session = Depends(get_db)):
    items = []
    added_summary = False
    for p in db.query(Paper).filter(Paper.topic_id == topic_id).all():
        summary = db.query(PaperSummary).filter_by(paper_id=p.id).first()
        if summary is None:
            source_chunks = (
                db.query(EvidenceChunk)
                .filter_by(paper_id=p.id)
                .order_by(EvidenceChunk.chunk_index)
                .limit(3)
                .all()
            )
            if source_chunks:
                summary = PaperSummary(
                    paper_id=p.id,
                    summary=" ".join(chunk.text for chunk in source_chunks)[:1200],
                    topics=[],
                    source_chunk_ids=[chunk.id for chunk in source_chunks],
                    method="extractive",
                )
                db.add(summary)
                added_summary = True
        source_pages = []
        if summary and summary.source_chunk_ids:
            source_pages = sorted(
                {
                    row[0]
                    for row in db.query(EvidenceChunk.page)
                    .filter(EvidenceChunk.id.in_(summary.source_chunk_ids))
                    .all()
                }
            )
        original_exists = False
        if p.original_storage_key:
            relative = Path(p.original_storage_key)
            candidate = DATA_ROOT / relative
            original_exists = (
                not relative.is_absolute()
                and ".." not in relative.parts
                and candidate.is_file()
            )
        items.append(
            {
                "id": p.id,
                "title": p.title,
                "authors": p.authors,
                "year": p.year,
                "doi": p.doi,
                "abstract": p.abstract,
                "metadata_sources": p.metadata_sources or {},
                "filename": p.filename,
                "pdf_available": original_exists,
                "chunk_count": len(p.chunks),
                "summary": summary.summary if summary else None,
                "topics": summary.topics if summary else [],
                "summary_method": summary.method if summary else None,
                "summary_source_pages": source_pages,
            }
        )
    if added_summary:
        db.commit()
        retrieval._fts_ready = False
    return items


@router.get("/papers/discover")
def discover_papers(q: str):
    query = q.strip()[:300]
    if len(query) < 3:
        raise HTTPException(422, "Enter at least three characters to search papers")
    try:
        response = httpx.get(
            "https://api.crossref.org/works",
            params={"query.bibliographic": query, "rows": 8},
            headers={"User-Agent": "LabProcessRAG/0.1 (scholarly paper discovery)"},
            timeout=12.0,
        )
        response.raise_for_status()
        records = response.json().get("message", {}).get("items", [])
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise HTTPException(
            502, "Crossref paper search is temporarily unavailable"
        ) from exc
    results = []
    for record in records:
        titles = record.get("title") or []
        if not titles:
            continue
        authors = [
            " ".join(
                part for part in [author.get("given"), author.get("family")] if part
            )
            for author in record.get("author", [])[:5]
        ]
        issued = (
            record.get("published-print")
            or record.get("published-online")
            or record.get("issued")
            or {}
        )
        date_parts = issued.get("date-parts", [[None]])
        links = record.get("link", [])
        pdf = next(
            (
                item.get("URL")
                for item in links
                if "pdf" in item.get("content-type", "").lower()
            ),
            None,
        )
        doi = record.get("DOI")
        results.append(
            {
                "title": titles[0],
                "authors": authors,
                "year": date_parts[0][0] if date_parts and date_parts[0] else None,
                "journal": (record.get("container-title") or [None])[0],
                "doi": doi,
                "doi_url": f"https://doi.org/{doi}" if doi else record.get("URL"),
                "pdf_url": pdf,
            }
        )
    return {"query": query, "provider": "Crossref", "results": results}


@router.get("/papers/{paper_id}/pdf")
def paper_original_pdf(paper_id: int, topic_id: int, db: Session = Depends(get_db)):
    paper = db.get(Paper, paper_id)
    if not paper or paper.topic_id != topic_id:
        raise HTTPException(404, "Paper not found in this research topic")
    try:
        payload = _read_paper_original(paper)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Original PDF is unavailable for this paper") from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(409, "The stored PDF failed its integrity check") from exc
    return Response(
        content=payload,
        media_type="application/pdf",
        headers={
            "Content-Disposition": "inline; filename=paper.pdf",
            "X-Content-Type-Options": "nosniff",
            "ETag": f'"{paper.original_sha256}"',
        },
    )


@router.get("/papers/{paper_id}/summary")
def paper_summary(paper_id: int, db: Session = Depends(get_db)):
    paper = db.get(Paper, paper_id)
    if not paper:
        raise HTTPException(404, "Paper not found")
    summary = db.query(PaperSummary).filter_by(paper_id=paper_id).first()
    if not summary:
        raise HTTPException(404, "Paper summary not found")
    sources = (
        db.query(EvidenceChunk)
        .filter(EvidenceChunk.id.in_(summary.source_chunk_ids))
        .order_by(EvidenceChunk.page, EvidenceChunk.chunk_index)
        .all()
    )
    return {
        "paper_id": paper.id,
        "title": paper.title,
        "summary": summary.summary,
        "topics": summary.topics,
        "method": summary.method,
        "source_pages": sorted({chunk.page for chunk in sources}),
        "evidence_ids": [chunk.id for chunk in sources],
    }


def _serialize_structured_analysis(
    db: Session, paper: Paper, saved: PaperStructuredAnalysis
):
    ids = {
        int(value) for value in (saved.used_evidence_ids or []) if str(value).isdigit()
    }
    chunks = (
        db.query(EvidenceChunk)
        .filter(EvidenceChunk.paper_id == paper.id, EvidenceChunk.id.in_(ids))
        .order_by(EvidenceChunk.page, EvidenceChunk.chunk_index)
        .all()
        if ids
        else []
    )
    return {
        "status": "completed",
        "paper_id": paper.id,
        "title": paper.title,
        "analysis": saved.analysis_json,
        "analysis_version": saved.analysis_version,
        "provider": saved.provider,
        "model": saved.model,
        "generated_at": saved.created_at.isoformat() + "Z",
        "sources": [
            {"evidence_id": chunk.id, "page": chunk.page, "section": chunk.section}
            for chunk in chunks
        ],
    }


@router.get("/papers/{paper_id}/structured-analysis")
def get_structured_paper_analysis(
    paper_id: int, topic_id: int, db: Session = Depends(get_db)
):
    paper = db.get(Paper, paper_id)
    if not paper or paper.topic_id != topic_id:
        raise HTTPException(404, "Paper not found in this research topic")
    saved = db.query(PaperStructuredAnalysis).filter_by(paper_id=paper.id).first()
    return (
        _serialize_structured_analysis(db, paper, saved)
        if saved
        else {
            "status": "not_generated",
            "paper_id": paper.id,
            "analysis": None,
            "sources": [],
        }
    )


@router.post("/papers/{paper_id}/structured-analysis")
def create_structured_paper_analysis(
    paper_id: int,
    topic_id: int,
    payload: dict | None = None,
    db: Session = Depends(get_db),
):
    paper = db.get(Paper, paper_id)
    if not paper or paper.topic_id != topic_id:
        raise HTTPException(404, "Paper not found in this research topic")
    saved = db.query(PaperStructuredAnalysis).filter_by(paper_id=paper.id).first()
    if saved and not bool((payload or {}).get("reanalyze")):
        return _serialize_structured_analysis(db, paper, saved)
    settings = AISettings.from_environment()
    try:
        provider = configured_provider(settings)
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from exc
    if provider is None:
        raise HTTPException(
            503,
            "Local Gemma is unavailable. Enable the configured Ollama model to analyze this paper.",
        )
    excerpts = select_evidence(db, paper, retrieval, maximum=16)
    if not excerpts:
        raise HTTPException(422, "This paper has no indexed text excerpts to analyze.")
    per_excerpt_chars = max(
        250, min(1000, (settings.context_tokens * 2) // max(1, len(excerpts)))
    )
    context = [
        {
            "evidence_id": item.id,
            "page": item.page,
            "section": item.section,
            "text": item.text[:per_excerpt_chars],
        }
        for item in excerpts
    ]
    semaphore = inference_semaphore()
    if not semaphore.acquire(timeout=30):
        raise HTTPException(
            503, "Another local AI request is running. Try again shortly."
        )
    try:
        raw = provider.analyze_paper_structure(paper.title, context)
    except LLMUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    finally:
        semaphore.release()
    try:
        analysis = validate_analysis(raw, {item.id for item in excerpts})
    except ValueError as exc:
        raise HTTPException(
            502, f"Structured analysis failed evidence validation: {exc}"
        ) from exc
    ids = sorted(
        {
            evidence_id
            for items in analysis.values()
            if isinstance(items, list)
            for item in items
            if isinstance(item, dict)
            for evidence_id in item.get("evidence_ids", [])
        }
    )
    # Commit only a fully validated new result; a failed reanalysis leaves the previous result intact.
    if saved:
        saved.analysis_json = analysis
        saved.provider = settings.provider
        saved.model = settings.ollama_model
        saved.used_evidence_ids = ids
        saved.analysis_status = "COMPLETED"
        saved.created_at = utc_now_naive()
    else:
        saved = PaperStructuredAnalysis(
            paper_id=paper.id,
            analysis_version="1",
            analysis_json=analysis,
            provider=settings.provider,
            model=settings.ollama_model,
            used_evidence_ids=ids,
            analysis_status="COMPLETED",
        )
        db.add(saved)
    try:
        db.commit()
        db.refresh(saved)
    except Exception:
        db.rollback()
        raise HTTPException(409, "Could not save structured paper analysis.")
    return _serialize_structured_analysis(db, paper, saved)


@router.get("/papers/{paper_id}/evidence")
def paper_evidence(
    paper_id: int, topic_id: int | None = None, db: Session = Depends(get_db)
):
    paper = db.get(Paper, paper_id)
    if not paper or (topic_id is not None and paper.topic_id != topic_id):
        raise HTTPException(404, "Paper not found")
    return [
        {"evidence_id": c.id, "page": c.page, "section": c.section, "text": c.text}
        for c in db.query(EvidenceChunk)
        .filter_by(paper_id=paper_id)
        .order_by(EvidenceChunk.page, EvidenceChunk.chunk_index)
    ]


@router.get("/search")
def search(
    q: str, limit: int = 10, topic_id: int | None = None, db: Session = Depends(get_db)
):
    return retrieval.search(db, q, limit, topic_id=topic_id)


@router.post("/search")
def search_post(payload: dict, db: Session = Depends(get_db)):
    return retrieval.search(
        db,
        str(payload.get("query", "")),
        int(payload.get("limit", 10)),
        topic_id=payload.get("topic_id"),
    )
