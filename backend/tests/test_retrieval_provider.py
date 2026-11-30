from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.db.database import Base
from app.db.models import EvidenceChunk, Paper, PaperSummary, ResearchTopic
from app.services.retrieval.provider import SQLiteFTSProvider


def test_fts_tracks_new_updated_and_deleted_paper_excerpts():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    provider = SQLiteFTSProvider()
    try:
        topic = ResearchTopic(name="retrieval-live-index")
        session.add(topic)
        session.flush()
        paper = Paper(title="Solvent mixing study", filename="mixing.pdf", topic_id=topic.id)
        session.add(paper)
        session.commit()

        assert provider.search(session, '"viscosity" (screening)') == []
        chunk = EvidenceChunk(paper_id=paper.id, page=3, section="Methods",
                             text="The screening viscosity was measured after solvent mixing.", chunk_index=0)
        session.add(chunk)
        session.commit()
        results = provider.search(session, '"viscosity" (screening)')
        assert [item["evidence_id"] for item in results] == [chunk.id]
        assert results[0]["page"] == 3
        assert 0.7 <= results[0]["relevance_score"] <= 1.15

        chunk.text = "The sample was stored at room temperature."
        session.commit()
        assert provider.search(session, "viscosity screening") == []

        session.delete(chunk)
        session.commit()
        assert provider.search(session, "room temperature") == []

        korean = EvidenceChunk(paper_id=paper.id, page=4, section="Methods",
                               text="수열합성 용액에서 화학종 분포를 기록했다.", chunk_index=1)
        session.add(korean)
        session.commit()
        spaced_query = provider.search(session, "수열 합성", topic_id=topic.id)
        assert [item["evidence_id"] for item in spaced_query] == [korean.id]
        assert spaced_query[0]["retrieved_via"] == "portable full text"
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_restarted_provider_reuses_fts_index_instead_of_rebuilding(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'reusable-fts.db'}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    SQLiteFTSProvider().ensure_index(session)
    observed_sql = []

    @event.listens_for(engine, "before_cursor_execute")
    def record_query(_conn, _cursor, statement, _parameters, _context, _executemany):
        observed_sql.append(statement.casefold())

    try:
        restarted_provider = SQLiteFTSProvider()
        restarted_provider.ensure_index(session)
        assert not any("rebuild" in statement for statement in observed_sql)

        topic = ResearchTopic(name="restarted-provider-index")
        session.add(topic)
        session.flush()
        paper = Paper(title="Live update", filename="live.pdf", topic_id=topic.id)
        session.add(paper)
        session.flush()
        chunk = EvidenceChunk(paper_id=paper.id, page=1, section="Results",
                             text="A newly uploaded catalyst phase result.", chunk_index=0)
        session.add(chunk)
        session.commit()

        results = restarted_provider.search(session, "catalyst phase")
        assert [item["evidence_id"] for item in results] == [chunk.id]
        assert not any("values('rebuild')" in statement for statement in observed_sql)
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_result_titles_are_loaded_with_one_query_for_multiple_papers():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    provider = SQLiteFTSProvider()
    try:
        topic = ResearchTopic(name="batched-paper-titles")
        session.add(topic)
        session.flush()
        papers = [Paper(title=f"Paper {i}", filename=f"paper-{i}.pdf", topic_id=topic.id)
                  for i in range(3)]
        session.add_all(papers)
        session.flush()
        session.add_all([
            EvidenceChunk(paper_id=paper.id, page=1, section="Results",
                          text="Catalyst mixing improves measured conversion.", chunk_index=0)
            for paper in papers
        ])
        session.commit()
        provider.ensure_index(session)
        paper_queries = []

        @event.listens_for(engine, "before_cursor_execute")
        def record_title_query(_conn, _cursor, statement, _parameters, _context, _executemany):
            normalized = " ".join(statement.casefold().split())
            if "from papers where papers.id in" in normalized:
                paper_queries.append(normalized)

        results = provider.search(session, "catalyst mixing conversion", topic_id=topic.id)

        assert len(results) == 3
        assert {item["paper_title"] for item in results} == {"Paper 0", "Paper 1", "Paper 2"}
        assert len(paper_queries) == 1
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_retrieval_is_topic_scoped_and_summary_only_hits_resolve_to_source_chunks():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    provider = SQLiteFTSProvider()
    try:
        first = ResearchTopic(name="retrieval-topic-a")
        second = ResearchTopic(name="retrieval-topic-b")
        session.add_all([first, second])
        session.flush()
        paper_a = Paper(title="A", filename="a.pdf", topic_id=first.id)
        paper_b = Paper(title="B", filename="b.pdf", topic_id=second.id)
        session.add_all([paper_a, paper_b])
        session.flush()
        source = EvidenceChunk(paper_id=paper_a.id, page=5, section="Results",
                               text="A measured rheology result.", chunk_index=0)
        other = EvidenceChunk(paper_id=paper_b.id, page=8, section="Results",
                              text="A measured rheology result.", chunk_index=0)
        session.add_all([source, other])
        session.flush()
        assert provider.search(session, "viscosity screening", topic_id=first.id) == []
        summary = PaperSummary(paper_id=paper_a.id, summary="viscosity screening context",
                               topics=["coating"], source_chunk_ids=[source.id, other.id])
        session.add(summary)
        session.commit()

        results = provider.search(session, "viscosity screening", topic_id=first.id)
        assert source.id in [item["evidence_id"] for item in results]
        assert other.id not in [item["evidence_id"] for item in results]
        assert any(item["retrieved_via"] == "paper summary" for item in results)
        assert provider.search(session, "viscosity screening", topic_id=second.id) == []
        unscoped = provider.search(session, "viscosity screening")
        assert source.id in [item["evidence_id"] for item in unscoped]
        assert other.id not in [item["evidence_id"] for item in unscoped]

        summary.summary = "roughness analysis context"
        session.commit()
        assert provider.search(session, "viscosity screening", topic_id=first.id) == []
        assert provider.search(session, "roughness analysis", topic_id=first.id)[0]["evidence_id"] == source.id

        session.delete(summary)
        session.commit()
        assert provider.search(session, "roughness analysis", topic_id=first.id) == []
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_summary_id_collision_never_adds_an_unrelated_chunk_as_evidence():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    provider = SQLiteFTSProvider()
    try:
        topic = ResearchTopic(name="summary-id-collision")
        session.add(topic)
        session.flush()
        source_paper = Paper(title="Summary source", filename="source.pdf", topic_id=topic.id)
        unrelated_paper = Paper(title="Unrelated same-topic paper", filename="other.pdf", topic_id=topic.id)
        session.add_all([source_paper, unrelated_paper])
        session.flush()
        source_chunk = EvidenceChunk(paper_id=source_paper.id, page=2, section="Methods",
                                     text="A documented coating protocol.", chunk_index=0)
        unrelated_chunk = EvidenceChunk(paper_id=unrelated_paper.id, page=7, section="Results",
                                        text="Unrelated catalytic conversion result.", chunk_index=0)
        session.add_all([source_chunk, unrelated_chunk])
        session.flush()
        # 요약과 근거 문단의 PK는 각 테이블 범위이므로, 숫자 ID를 의도적으로 충돌시킨다.
        summary = PaperSummary(id=unrelated_chunk.id, paper_id=source_paper.id,
                               summary="coating protocol indexed only in this summary",
                               topics=[], source_chunk_ids=[source_chunk.id])
        session.add(summary)
        session.commit()

        results = provider.search(session, "coating protocol", topic_id=topic.id)
        returned_ids = {item["evidence_id"] for item in results}
        assert source_chunk.id in returned_ids
        assert unrelated_chunk.id not in returned_ids
        assert all(item["paper_title"] == "Summary source" for item in results)
    finally:
        session.close()
        Base.metadata.drop_all(engine)
        engine.dispose()
