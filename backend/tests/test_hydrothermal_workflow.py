from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import worker
from app.db.database import Base, get_db
from app.db.models import SimulationRun
from app.main import app


def test_recorded_hydrothermal_stage_is_selected_and_saved_by_durable_workflow(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'hydrothermal-workflow.db'}",
                           connect_args={"check_same_thread": False, "timeout": 20})
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(worker, "SessionLocal", sessions)

    def get_test_db():
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = get_test_db
    try:
        with TestClient(app) as client:
            topic = client.post("/api/topics", json={"name": "Hydrothermal workflow", "description": ""}).json()
            experiment = client.post("/api/experiments", json={
                "topic_id": topic["id"], "name": "Water-state reference", "target": "aqueous process",
                "status": "success", "steps": [{"name": "Hydrothermal synthesis", "variables": [
                    {"name": "Temperature", "value": "150", "unit": "°C"},
                    {"name": "Hold time", "value": "90", "unit": "min"},
                ]}],
            }).json()
            step_id = experiment["steps"][0]["id"]
            response = client.post("/api/workflows/plan", json={
                "topic_id": topic["id"], "experiment_id": experiment["id"],
                "goal": "hydrothermal water saturation pressure reference", "enqueue": True,
            })
            assert response.status_code == 202, response.text
            body = response.json()
            assert body["plan"]["selected_tool_id"] == "hydrothermal.water_state.v1"
            node = body["workflow"]["nodes"][0]
            assert node["tool_id"] == "hydrothermal.water_state.v1"
            assert node["inputs"]["inputs"] == {"temperature_c": 150.0, "hold_time_h": 1.5}
            assert node["inputs"]["process_step_id"] == step_id

            assert worker.run_once("hydrothermal-workflow-test")
            finished = client.get(f"/api/workflows/{body['workflow']['id']}?topic_id={topic['id']}")
            assert finished.status_code == 200
            assert finished.json()["status"] == "COMPLETED"
            output = finished.json()["nodes"][0]["output"]
            assert output["validation"]["valid"]
            assert output["typed_outputs"]["results.pure_water_saturation_pressure_mpa_abs"]["value"] > 0
            assert "not a rated-autoclave pressure calculation" in output["typed_outputs"][
                "results.pure_water_saturation_pressure_mpa_abs"]["limitations"][0]

            db = sessions()
            try:
                saved = db.query(SimulationRun).filter_by(experiment_id=experiment["id"]).one()
                assert saved.process_step_id == step_id
                assert saved.model_id == "hydrothermal.water_state.v1"
                assert saved.result_json["provenance"]["review_status"] == "COMPUTED"
            finally:
                db.close()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
