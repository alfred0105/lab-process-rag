"""Topic-scoped FTS retrieval with live index maintenance and LIKE fallback."""
from __future__ import annotations

import logging
import re
import weakref

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db.models import EvidenceChunk, Paper, PaperSummary

logger = logging.getLogger(__name__)


class RetrievalProvider:
    def search(self, db: Session, query: str, limit: int = 10, topic_id: int | None = None):
        raise NotImplementedError


class SQLiteFTSProvider(RetrievalProvider):
    """FTS5 BM25 search; external-content triggers keep uploaded evidence searchable."""

    def __init__(self):
        # API 테스트와 내장 앱은 provider 하나를 여러 SQLite DB에서 공유할 수 있어
        # 인덱스 준비 상태를 provider 전역이 아니라 DB engine별로 보관한다.
        self._ready_engines = weakref.WeakSet()

    def ensure_index(self, db: Session):
        engine = db.get_bind()
        if engine in self._ready_engines:
            return
        try:
            existing = db.execute(text(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
                "('evidence_fts','paper_summary_fts')"
            )).scalars().all()
            existing_triggers = set(db.execute(text(
                "SELECT name FROM sqlite_master WHERE type='trigger' AND name IN "
                "('evidence_fts_ai','evidence_fts_ad','evidence_fts_au',"
                "'paper_summary_fts_ai','paper_summary_fts_ad','paper_summary_fts_au')"
            )).scalars().all())
            expected_triggers = {"evidence_fts_ai", "evidence_fts_ad", "evidence_fts_au",
                                 "paper_summary_fts_ai", "paper_summary_fts_ad", "paper_summary_fts_au"}
            rebuild = len(existing) != 2 or existing_triggers != expected_triggers
            db.execute(text("CREATE VIRTUAL TABLE IF NOT EXISTS evidence_fts USING "
                            "fts5(text, content='evidence_chunks', content_rowid='id')"))
            db.execute(text("CREATE VIRTUAL TABLE IF NOT EXISTS paper_summary_fts USING "
                            "fts5(summary, topics, content='paper_summaries', content_rowid='id')"))
            # external-content FTS는 원본 테이블 변경을 자동 반영하지 않으므로,
            # PDF 문단과 요약의 추가·수정·삭제를 검색 인덱스에 동기화한다.
            db.execute(text("CREATE TRIGGER IF NOT EXISTS evidence_fts_ai AFTER INSERT ON evidence_chunks BEGIN "
                            "INSERT INTO evidence_fts(rowid,text) VALUES(new.id,new.text); END"))
            db.execute(text("CREATE TRIGGER IF NOT EXISTS evidence_fts_ad AFTER DELETE ON evidence_chunks BEGIN "
                            "INSERT INTO evidence_fts(evidence_fts,rowid,text) VALUES('delete',old.id,old.text); END"))
            db.execute(text("CREATE TRIGGER IF NOT EXISTS evidence_fts_au AFTER UPDATE ON evidence_chunks BEGIN "
                            "INSERT INTO evidence_fts(evidence_fts,rowid,text) VALUES('delete',old.id,old.text); "
                            "INSERT INTO evidence_fts(rowid,text) VALUES(new.id,new.text); END"))
            db.execute(text("CREATE TRIGGER IF NOT EXISTS paper_summary_fts_ai AFTER INSERT ON paper_summaries BEGIN "
                            "INSERT INTO paper_summary_fts(rowid,summary,topics) "
                            "VALUES(new.id,new.summary,CAST(new.topics AS TEXT)); END"))
            db.execute(text("CREATE TRIGGER IF NOT EXISTS paper_summary_fts_ad AFTER DELETE ON paper_summaries BEGIN "
                            "INSERT INTO paper_summary_fts(paper_summary_fts,rowid,summary,topics) "
                            "VALUES('delete',old.id,old.summary,CAST(old.topics AS TEXT)); END"))
            db.execute(text("CREATE TRIGGER IF NOT EXISTS paper_summary_fts_au AFTER UPDATE ON paper_summaries BEGIN "
                            "INSERT INTO paper_summary_fts(paper_summary_fts,rowid,summary,topics) "
                            "VALUES('delete',old.id,old.summary,CAST(old.topics AS TEXT)); "
                            "INSERT INTO paper_summary_fts(rowid,summary,topics) "
                            "VALUES(new.id,new.summary,CAST(new.topics AS TEXT)); END"))
            # 색인이나 트리거가 처음 설치될 때만 전체 재구축하고,
            # 정상적인 서버 재시작에서는 논문 전체를 다시 스캔하지 않는다.
            if rebuild:
                db.execute(text("INSERT INTO evidence_fts(evidence_fts) VALUES('rebuild')"))
                db.execute(text("INSERT INTO paper_summary_fts(paper_summary_fts) VALUES('rebuild')"))
            db.commit()
            self._ready_engines.add(engine)
        except SQLAlchemyError:
            db.rollback()
            logger.warning("SQLite FTS5 unavailable; retrieval will use the portable LIKE fallback.", exc_info=True)

    @staticmethod
    def _tokens(query: str) -> list[str]:
        # 사용자 검색어의 FTS 연산자와 문장부호는 구분자로 처리한다.
        # 인용부호나 괄호 하나 때문에 검색 전체가 실패하는 일을 막는다.
        return list(dict.fromkeys(re.findall(r"[^\W_]+", query, flags=re.UNICODE)))[:24]

    @staticmethod
    def _rrf(rank: int, *, weight: float) -> float:
        # 상수 61로 scale해 순위는 보존하면서 UI에서 0.01 단위로만 보이지 않게 한다.
        # 이 값은 relevance probability가 아니라 두 ranked list의 가중 결합점수다.
        return weight * 61 / (60 + rank)

    def search(self, db: Session, query: str, limit: int = 10, topic_id: int | None = None):
        self.ensure_index(db)
        terms = self._tokens(query or "")
        if not terms:
            return []
        limit = max(1, min(int(limit), 100))
        match_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
        try:
            summary_sql = (
                "SELECT ps.id AS rowid, bm25(paper_summary_fts) AS rank "
                "FROM paper_summary_fts JOIN paper_summaries ps ON ps.id=paper_summary_fts.rowid "
                "JOIN papers p ON p.id=ps.paper_id WHERE paper_summary_fts MATCH :q "
                "AND p.topic_id=:topic_id ORDER BY rank LIMIT :candidate_limit"
                if topic_id is not None else
                "SELECT rowid, bm25(paper_summary_fts) AS rank FROM paper_summary_fts "
                "WHERE paper_summary_fts MATCH :q ORDER BY rank LIMIT :candidate_limit"
            )
            full_sql = (
                "SELECT ec.id AS rowid, bm25(evidence_fts) AS rank FROM evidence_fts "
                "JOIN evidence_chunks ec ON ec.id=evidence_fts.rowid JOIN papers p ON p.id=ec.paper_id "
                "WHERE evidence_fts MATCH :q AND p.topic_id=:topic_id ORDER BY rank LIMIT :candidate_limit"
                if topic_id is not None else
                "SELECT rowid, bm25(evidence_fts) AS rank FROM evidence_fts "
                "WHERE evidence_fts MATCH :q ORDER BY rank LIMIT :candidate_limit"
            )
            params = {"q": match_query, "topic_id": topic_id, "candidate_limit": min(limit * 4, 400)}
            summary_rows = db.execute(text(summary_sql), params).all()
            full_rows = db.execute(text(full_sql), params).all()

            # 원문과 요약의 BM25 원점수는 서로 직접 비교하기 어려우므로
            # 각 목록의 순위 기반 reciprocal-rank fusion으로 후보를 합친다.
            fused: dict[int, float] = {}
            for rank, row in enumerate(full_rows, start=1):
                fused[row.rowid] = self._rrf(rank, weight=0.7)
            summaries = []
            via_summary_ids: set[int] = set()
            if summary_rows:
                summary_ids = [row.rowid for row in summary_rows]
                summary_query = db.query(PaperSummary).filter(PaperSummary.id.in_(summary_ids))
                if topic_id is not None:
                    summary_query = summary_query.join(Paper).filter(Paper.topic_id == topic_id)
                summaries = summary_query.all()
                # 요약의 출처 ID가 같은 논문에 속하는지 다시 확인해,
                # table별 PK 숫자가 우연히 겹친 다른 문단을 근거로 섞지 못하게 한다.
                summaries_by_id = {summary.id: summary for summary in summaries}
                source_papers = {chunk_id: summary.paper_id for summary in summaries
                                 for chunk_id in summary.source_chunk_ids}
                linked_ids = list(source_papers)
                if linked_ids:
                    linked_query = db.query(EvidenceChunk).join(Paper).filter(EvidenceChunk.id.in_(linked_ids))
                    if topic_id is not None:
                        linked_query = linked_query.filter(Paper.topic_id == topic_id)
                    linked_chunks = {chunk.id: chunk for chunk in linked_query.all()
                                     if source_papers.get(chunk.id) == chunk.paper_id}
                    # 요약 순위는 출처로 지정된 문단에만 전달하고, 요약 테이블의 ID는
                    # 근거 문단 점수에 직접 넣지 않아 서로 다른 표의 PK 충돌을 막는다.
                    for rank, row in enumerate(summary_rows, start=1):
                        summary = summaries_by_id.get(row.rowid)
                        if summary is None:
                            continue
                        for chunk_id in summary.source_chunk_ids:
                            chunk = linked_chunks.get(chunk_id)
                            if chunk is None or chunk.paper_id != summary.paper_id:
                                continue
                            fused[chunk.id] = fused.get(chunk.id, 0.0) + self._rrf(rank, weight=0.3)
                            via_summary_ids.add(chunk.id)

            if not fused:
                return self._like_search(db, terms, limit, topic_id)
            ids = sorted(fused, key=lambda item: (-fused[item], item))
            chunk_query = db.query(EvidenceChunk).filter(EvidenceChunk.id.in_(ids))
            if topic_id is not None:
                chunk_query = chunk_query.join(Paper).filter(Paper.topic_id == topic_id)
            by_id = {chunk.id: chunk for chunk in chunk_query.all()}
            paper_titles = self._paper_titles(db, [chunk.paper_id for chunk in by_id.values()])
            return [self._format(by_id[item], fused[item], paper_titles,
                                 "hybrid summary + full text" if item in via_summary_ids and item in {r.rowid for r in full_rows}
                                 else "paper summary" if item in via_summary_ids else "full text")
                    for item in ids if item in by_id][:limit]
        except SQLAlchemyError:
            db.rollback()
            logger.warning("FTS query failed; using all query terms in the portable LIKE fallback.", exc_info=True)
            return self._like_search(db, terms, limit, topic_id)

    def _like_search(self, db: Session, terms: list[str], limit: int, topic_id: int | None):
        """띄어쓰기·형태 차이로 FTS가 0건일 때만 원문/요약 보조검색을 한다."""
        from sqlalchemy import String, cast, or_

        text_filters = [EvidenceChunk.text.ilike(f"%{term}%") for term in terms]
        chunk_query = db.query(EvidenceChunk).join(Paper).filter(or_(*text_filters))
        if topic_id is not None:
            chunk_query = chunk_query.filter(Paper.topic_id == topic_id)
        scored: dict[int, tuple[EvidenceChunk, float, bool]] = {}
        for chunk in chunk_query.limit(1000).all():
            text_value = chunk.text.casefold()
            hits = sum(term.casefold() in text_value for term in terms)
            if hits:
                scored[chunk.id] = (chunk, hits / len(terms), False)

        summary_filters = [PaperSummary.summary.ilike(f"%{term}%") for term in terms]
        summary_filters.append(cast(PaperSummary.topics, String).ilike(f"%{terms[0]}%"))
        summary_query = db.query(PaperSummary).join(Paper).filter(or_(*summary_filters))
        if topic_id is not None:
            summary_query = summary_query.filter(Paper.topic_id == topic_id)
        summaries = summary_query.limit(100).all()
        source_papers = {chunk_id: summary.paper_id for summary in summaries
                         for chunk_id in summary.source_chunk_ids}
        summary_by_paper = {summary.paper_id: (summary.summary + " " + " ".join(map(str, summary.topics or []))).casefold()
                            for summary in summaries}
        linked_ids = list(source_papers)
        if linked_ids:
            linked_query = db.query(EvidenceChunk).join(Paper).filter(EvidenceChunk.id.in_(linked_ids))
            if topic_id is not None:
                linked_query = linked_query.filter(Paper.topic_id == topic_id)
            for chunk in linked_query.limit(1000).all():
                if source_papers.get(chunk.id) != chunk.paper_id:
                    continue
                summary_text = summary_by_paper.get(chunk.paper_id, "")
                hits = sum(term.casefold() in summary_text for term in terms)
                score = 0.75 * hits / len(terms)
                previous = scored.get(chunk.id)
                scored[chunk.id] = (chunk, max(score, previous[1] if previous else 0.0), True)

        ranked = sorted(scored.values(), key=lambda item: (-item[1], item[0].id))[:limit]
        paper_titles = self._paper_titles(db, [chunk.paper_id for chunk, _, _ in ranked])
        return [self._format(chunk, score, paper_titles, "portable summary + full text" if from_summary
                             else "portable full text")
                for chunk, score, from_summary in ranked]

    @staticmethod
    def _paper_titles(db: Session, paper_ids: list[int]) -> dict[int, str]:
        """선택된 근거의 제목만 묶어 조회해 문단 수에 비례하는 DB 왕복을 막는다."""
        if not paper_ids:
            return {}
        return dict(db.query(Paper.id, Paper.title).filter(Paper.id.in_(set(paper_ids))).all())

    @staticmethod
    def _format(chunk: EvidenceChunk, score: float, paper_titles: dict[int, str],
                retrieved_via: str = "full text"):
        return {"evidence_id": chunk.id, "paper_id": chunk.paper_id,
                "paper_title": paper_titles.get(chunk.paper_id, "Unknown"), "page": chunk.page,
                "section": chunk.section, "text": chunk.text, "relevance_score": score,
                "source_type": "paper", "retrieved_via": retrieved_via}
