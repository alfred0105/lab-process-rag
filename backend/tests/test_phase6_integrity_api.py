import pytest
from fastapi import HTTPException
from starlette.requests import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base
from app.db.models import EvidenceChunk, Experiment, Paper, ResearchTopic
from app.api import hybrid_decisions
from app.api.hybrid_decisions import HybridInferIn, enforce_research_access, infer, resolve_topic_evidence, runtime_status


def request_from(peer):
    return Request({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "POST", "scheme": "http", "path": "/api/decisions/hybrid/infer",
        "raw_path": b"/api/decisions/hybrid/infer", "query_string": b"", "headers": [],
        "client": (peer, 43210), "server": ("127.0.0.1", 8000)})


def test_local_single_user_access_accepts_loopback_socket_peer_only():
    assert enforce_research_access(request_from("127.0.0.1")) == "LOCAL_SINGLE_USER_LOOPBACK_PEER"
    assert enforce_research_access(request_from("::1")) == "LOCAL_SINGLE_USER_LOOPBACK_PEER"
    with pytest.raises(HTTPException) as error:
        enforce_research_access(request_from("192.168.1.44"))
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "LOCAL_ONLY_RESEARCH_API"


def test_multi_user_without_authentication_disables_research_access():
    with pytest.raises(HTTPException) as error:
        enforce_research_access(request_from("127.0.0.1"), deployment_mode="AUTHENTICATED_MULTI_USER")
    assert error.value.status_code == 503
    assert error.value.detail["code"] == "AUTHENTICATION_REQUIRED"


def test_unknown_deployment_mode_fails_closed():
    with pytest.raises(HTTPException) as error:
        enforce_research_access(request_from("127.0.0.1"), deployment_mode="PUBLIC")
    assert error.value.status_code == 503
    assert error.value.detail["code"] == "UNSUPPORTED_DEPLOYMENT_MODE"


def test_runtime_status_reports_the_enforced_deployment_boundary(monkeypatch):
    monkeypatch.setenv("LAB_PROCESS_RAG_DEPLOYMENT_MODE", "LOCAL_SINGLE_USER")
    local = runtime_status()
    assert local["deployment_mode"] == "LOCAL_SINGLE_USER"
    assert local["research_access_control"] == "LOCAL_SINGLE_USER_LOOPBACK_PEER"
    monkeypatch.setenv("LAB_PROCESS_RAG_DEPLOYMENT_MODE", "AUTHENTICATED_MULTI_USER")
    multi_user = runtime_status()
    assert multi_user["deployment_mode"] == "AUTHENTICATED_MULTI_USER"
    assert multi_user["research_access_control"] == "AUTHENTICATION_REQUIRED"


def test_synthetic_decision_head_is_not_reported_as_research_ready(monkeypatch, tmp_path):
    torch = pytest.importorskip("torch")
    from app.services.decision_head import ACTIONS
    from app.services.phase6_hybrid import ARTIFACT_VERSION, CONTEXT_ADAPTER_VERSION, MODEL_ID, MODEL_REVISION

    artifact_path = tmp_path / "head.pt"
    artifact_path.touch()
    artifact = {
        "artifact_version": ARTIFACT_VERSION, "model_id": MODEL_ID, "model_revision": MODEL_REVISION,
        "tokenizer_revision": MODEL_REVISION, "context_adapter_version": CONTEXT_ADAPTER_VERSION,
        "action_mapping_version": "decision-actions-v1", "action_mapping": list(ACTIONS),
        "head_layers": [28], "head_state_dict": {}, "training_group_ids": ["train"],
        "calibration_group_ids": ["calibration"], "evaluation_group_ids": ["evaluation"],
        "source_label": "SYNTHETIC_SANDBOX", "final_confidence_threshold": 0.5,
    }
    monkeypatch.setattr(hybrid_decisions, "_artifact_path", lambda: artifact_path)
    monkeypatch.setattr(hybrid_decisions, "_default_model_path", lambda: tmp_path / "missing-model")
    monkeypatch.setattr(torch, "load", lambda *_args, **_kwargs: artifact)

    status = hybrid_decisions.models()

    assert status["decision_head_trained"] is True
    assert status["decision_head_source_label"] == "SYNTHETIC_SANDBOX"
    assert status["research_decision_ready"] is False

    artifact["source_label"] = "RESEARCHER_REVIEWED"
    reviewed_status = hybrid_decisions.models()
    assert reviewed_status["research_decision_ready"] is True


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    topics = [ResearchTopic(name="topic-a"), ResearchTopic(name="topic-b")]
    session.add_all(topics)
    session.flush()
    papers = [Paper(title="Paper A", filename="a.pdf", topic_id=topics[0].id),
              Paper(title="Paper B", filename="b.pdf", topic_id=topics[1].id)]
    session.add_all(papers)
    session.flush()
    chunks = [EvidenceChunk(paper_id=papers[0].id, page=2, section="Results", text="A evidence", chunk_index=0),
              EvidenceChunk(paper_id=papers[1].id, page=3, section="Methods", text="B evidence", chunk_index=0)]
    session.add_all(chunks)
    session.commit()
    yield session, topics, chunks
    session.close()
    Base.metadata.drop_all(engine)


def test_hybrid_request_requires_explicit_mode():
    with pytest.raises(ValueError):
        HybridInferIn(user_request="test")


def test_server_resolves_only_existing_evidence_in_selected_topic(db):
    session, topics, chunks = db
    found = resolve_topic_evidence(session, topics[0].id, [chunks[0].id])
    assert found[0]["_server_verified"] is True
    assert found[0]["evidence_status"] == "RETRIEVED_UNREVIEWED"
    assert "A evidence" == found[0]["text"]
    with pytest.raises(HTTPException) as error:
        resolve_topic_evidence(session, topics[0].id, [chunks[1].id])
    assert error.value.status_code == 422
    assert error.value.detail["code"] == "EVIDENCE_REFERENCE_INVALID"


def test_missing_or_fabricated_citation_is_rejected(db):
    session, topics, _chunks = db
    with pytest.raises(HTTPException):
        resolve_topic_evidence(session, topics[0].id, [999999])


def test_research_mode_rejects_client_state_even_when_experiment_is_also_given(db):
    session, topics, _chunks = db
    experiment = Experiment(code="EXP-X", name="test", target="test", status="COMPLETE",
        demo=False, topic_id=topics[0].id)
    session.add(experiment)
    session.commit()
    payload = HybridInferIn(mode="research", topic_id=topics[0].id, experiment_id=experiment.id,
        scientific_state={"schema_version": "scientific-state-v2", "provenance": {"validity": "VALID"}},
        user_request="run")
    with pytest.raises(HTTPException) as error:
        infer(payload, request_from("127.0.0.1"), session)
    assert error.value.status_code == 422
    assert error.value.detail["code"] == "CLIENT_STATE_NOT_TRUSTED"


def test_research_inference_rejects_remote_peer_before_topic_lookup(db):
    _session, _topics, _chunks = db
    payload = HybridInferIn(mode="research", topic_id=99999, experiment_id=99999, user_request="run")
    with pytest.raises(HTTPException) as error:
        infer(payload, request_from("198.51.100.27"), _session)
    assert error.value.status_code == 403
    assert error.value.detail["code"] == "LOCAL_ONLY_RESEARCH_API"


def test_research_mode_requires_quality_verified_server_record(db):
    session, topics, _chunks = db
    experiment = Experiment(code="EXP-Y", name="test", target="test", status="COMPLETE",
        demo=False, topic_id=topics[0].id)
    session.add(experiment)
    session.commit()
    payload = HybridInferIn(mode="research", topic_id=topics[0].id, experiment_id=experiment.id,
        user_request="run")
    with pytest.raises(HTTPException) as error:
        infer(payload, request_from("127.0.0.1"), session)
    assert error.value.status_code == 422
    assert error.value.detail["code"] == "RESEARCH_STATE_NOT_VERIFIED"
