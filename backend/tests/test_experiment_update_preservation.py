from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base, get_db
from app.main import app


def test_experiment_update_keeps_run_identity_and_child_records(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'experiment-update.db'}",
        connect_args={"check_same_thread": False},
    )
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def get_test_db():
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = get_test_db
    try:
        with TestClient(app) as client:
            topic = client.post(
                "/api/topics", json={"name": "Update preservation", "description": ""}
            ).json()
            created = client.post(
                "/api/experiments",
                json={
                    "topic_id": topic["id"],
                    "name": "Original run",
                    "target": "sample",
                    "date": "2026-11-28",
                    "operator": "Researcher A",
                    "steps": [{"name": "Mixing"}],
                },
            ).json()
            step_id = created["steps"][0]["id"]
            log = client.post(
                f"/api/experiments/{created['id']}/steps/{step_id}/logs",
                json={"label": "stirring speed", "value": "500", "unit": "rpm"},
            ).json()
            stage = client.post(
                f"/api/experiments/{created['id']}/steps/{step_id}/subexperiments",
                json={"name": "Mixing trial A", "conditions": [], "results": []},
            ).json()

            updated = client.put(
                f"/api/experiments/{created['id']}",
                json={
                    "name": "Corrected run title",
                    "target": "sample",
                    "status": "running",
                    "notes": "Updated metadata only",
                },
            )
            assert updated.status_code == 200, updated.text
            record = updated.json()
            assert record["id"] == created["id"]
            assert record["name"] == "Corrected run title"
            assert record["date"] == "2026-11-28"
            assert record["operator"] == "Researcher A"
            assert record["steps"][0]["id"] == step_id
            assert [item["id"] for item in record["step_logs"]] == [log["id"]]
            assert [item["id"] for item in record["stage_experiments"]] == [stage["id"]]

            rejected_replacement = client.put(
                f"/api/experiments/{created['id']}",
                json={
                    "name": "Should not replace process",
                    "target": "sample",
                    "steps": [{"name": "Different process"}],
                },
            )
            assert rejected_replacement.status_code == 409
            unchanged = client.get(f"/api/experiments/{created['id']}").json()
            assert unchanged["steps"][0]["id"] == step_id
            assert unchanged["steps"][0]["name"] == "Mixing"
            assert unchanged["step_logs"][0]["id"] == log["id"]
            assert unchanged["stage_experiments"][0]["id"] == stage["id"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
