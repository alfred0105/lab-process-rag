from app import worker
from app.db.database import Base, get_db
from app.db.models import SimulationRun
from app.main import app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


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


def test_coating_drying_thermal_and_hydrothermal_nodes_run_in_one_durable_workflow(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'coating-growth-workflow.db'}",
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
    simulation_inputs = {
        "spin": {"substrate_length_mm": 25, "substrate_width_mm": 25, "dispensed_volume_ml": 0.05,
            "density_kg_m3": 850, "dynamic_viscosity_pa_s": 0.002, "coating_cycles": 2,
            "spin_program": [{"rpm": 500, "duration_s": 5}, {"rpm": 3000, "duration_s": 30}]},
        "drying": {"solids_volume_fraction": 0.04, "solid_molar_volume_m3_mol": 0.0001,
            "solvents": [{"solvent_id": "ethanol", "volume_fraction": 1}], "temperature_c": 25,
            "mass_transfer_m_s": 0.001, "duration_s": 120},
        "thermal": {"ambient_temperature_c": 25, "anneal_temperature_c": 130,
            "ramp_rate_c_min": 0, "hold_time_min": 5},
        "hydrothermal": {"temperature_c": 90, "hold_time_h": 2},
    }
    try:
        with TestClient(app) as client:
            topic = client.post("/api/topics", json={"name": "Coating to hydrothermal growth", "description": ""}).json()
            experiment = client.post("/api/experiments", json={
                "topic_id": topic["id"], "name": "Coating and growth chain", "target": "film process",
                "status": "planned", "steps": [],
            }).json()
            response = client.post("/api/workflows/plan", json={
                "topic_id": topic["id"], "experiment_id": experiment["id"],
                "goal": "spin coating, film drying and hydrothermal growth",
                "simulation_inputs": simulation_inputs, "enqueue": True,
            })
            assert response.status_code == 202, response.text
            body = response.json()
            expected = ["experiment.data_quality.v1", "coating.spin.ebp.v1", "coating.drying.solvent.v1",
                "coating.thermal.profile.v1", "hydrothermal.water_state.v1"]
            assert [node["tool_id"] for node in body["workflow"]["nodes"]] == expected
            assert body["workflow"]["nodes"][-1]["depends_on"] == ["thermal_profile"]

            for _ in expected:
                assert worker.run_once("combined-process-workflow-test")
            finished = client.get(f"/api/workflows/{body['workflow']['id']}?topic_id={topic['id']}")
            assert finished.status_code == 200
            assert finished.json()["status"] == "COMPLETED"
            nodes = finished.json()["nodes"]
            assert [node["status"] for node in nodes] == ["COMPLETED"] * len(expected)
            pressure = nodes[-1]["output"]["typed_outputs"]["results.pure_water_saturation_pressure_mpa_abs"]
            assert pressure["value"] > 0
            assert "growth" in " ".join(nodes[-1]["output"]["result"]["limitations"]).casefold()
            assert nodes[2]["output"]["handoff_provenance"][0]["source_id"].startswith("simulation-run:")
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
