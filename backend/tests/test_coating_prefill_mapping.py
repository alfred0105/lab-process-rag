import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.database import Base, get_db
from app.db.models import Experiment, ProcessStep, ResearchTopic
from app.main import app
from app.services.llm import AISettings, LLMUnavailable, OllamaProvider
from app.services.simulation.coating_prefill import apply_gemma_coating_map


def _user_recipe():
    return {
        "id": 7,
        "code": "EXP-USER-RECIPE",
        "name": "Zinc acetate ethanol coating",
        "target": "zinc oxide coating",
        "materials": [
            {"name": "zinc acetate dihydrate", "amount": "0.2223", "unit": "g", "role": "precursor"},
            {"name": "ethanol", "amount": "20", "unit": "mL", "role": "solvent"},
            {"name": "MEA", "amount": "36", "unit": "μL", "role": "complexing_agent"},
        ],
        "steps": [
            {"name": "Spin coating", "variables": [
                {"name": "Dispense volume", "value": "50", "unit": "μL"},
                {"name": "Stage 1 rpm", "value": "500", "unit": "rpm"},
                {"name": "Stage 1 duration", "value": "5", "unit": "s"},
                {"name": "Stage 2 rpm", "value": "3000", "unit": "rpm"},
                {"name": "Stage 2 duration", "value": "30", "unit": "s"},
            ]},
            {"name": "Drying", "variables": [
                {"name": "Drying temperature", "value": "130", "unit": "°C"},
                {"name": "Drying time", "value": "5", "unit": "min"},
            ]},
        ],
        "results": [],
    }


def _mapping():
    return {
        "bindings": [
            {"target": "dispensed_volume_ml", "source_path": "steps.0.variables[0].value"},
            {"target": "drying_temperature_c", "source_path": "steps.1.variables[0].value"},
            {"target": "drying_duration_s", "source_path": "steps.1.variables[1].value"},
        ],
        "material_roles": [
            {"material_index": 0, "role": "precursor"},
            {"material_index": 1, "role": "solvent"},
            {"material_index": 2, "role": "complexing_agent"},
        ],
        "missing_inputs": [],
        "notes": [],
    }


def test_saved_recipe_maps_stages_and_reports_only_measured_input_gaps():
    result = apply_gemma_coating_map(_user_recipe(), _mapping(), coating_cycles=5)
    inputs = result["simulation_inputs"]

    assert inputs["dispensed_volume_ml"] == 0.05
    assert inputs["coating_cycles"] == 5
    assert inputs["spin_program"] == [
        {"rpm": 500.0, "duration_s": 5.0, "source_step_index": 0, "stage_index": 0},
        {"rpm": 3000.0, "duration_s": 30.0, "source_step_index": 0, "stage_index": 1},
    ]
    assert inputs["drying_temperature_c"] == 130.0
    assert inputs["drying_duration_s"] == 300.0
    assert result["chemistry_estimate"]["status"] == "DETERMINISTIC_STOICHIOMETRY_ESTIMATE"
    assert result["chemistry_estimate"]["zinc_amount_mmol"] > 1.0
    assert result["property_estimate"]["status"] == "SCREENING_ESTIMATE_SOLUTE_EXCLUDED"
    assert result["will_run_spin_simulation"] is False
    assert result["will_run_drying_simulation"] is False
    assert {item["field"] for item in result["spin_missing_inputs"]} >= {"substrate_length_mm", "substrate_width_mm"}
    assert "nonvolatile_volume_fraction" in {item["field"] for item in result["drying_missing_inputs"]}
    dependencies = {item["field"]: item for item in result["dependency_plan"]}
    assert dependencies["substrate_length_mm"]["action_en"].startswith("Measure the substrate length")
    assert dependencies["drying_mass_transfer_m_s"]["auto_run"] is False
    assert {"drying_duration_s", "solvent_id"}.isdisjoint({item["field"] for item in result["drying_missing_inputs"]})
    model_omitted_dry_time = {**_mapping(), "bindings": [item for item in _mapping()["bindings"] if item["target"] != "drying_duration_s"]}
    recovered = apply_gemma_coating_map(_user_recipe(), model_omitted_dry_time, coating_cycles=5)
    assert recovered["simulation_inputs"]["drying_duration_s"] == 300.0
    assert recovered["provenance"]["drying_duration_s"]["mapping"] == "saved_record_label_fallback"


def test_prefill_never_invents_coating_cycle_count_and_recovers_only_labeled_saved_value():
    result = apply_gemma_coating_map(_user_recipe(), _mapping())
    assert result["simulation_inputs"]["coating_cycles"] is None
    assert not result["will_run_spin_simulation"]
    assert "coating_cycles" in {item["field"] for item in result["spin_missing_inputs"]}

    recipe = _user_recipe()
    recipe["steps"][0]["variables"].append({"name": "Coating cycles", "value": "5", "unit": "cycles"})
    recovered = apply_gemma_coating_map(recipe, _mapping())
    assert recovered["simulation_inputs"]["coating_cycles"] == 5
    assert recovered["provenance"]["coating_cycles"]["mapping"] == "saved_record_label_fallback"


def test_malformed_model_array_items_do_not_crash_saved_recipe_mapping():
    mapping={**_mapping(),"bindings":["not an object",*_mapping()["bindings"]],
        "material_roles":["solvent",{"material_index":1,"role":"solvent"}],
        "missing_inputs":["not a structured missing-input item"],"notes":"not a list"}
    result=apply_gemma_coating_map(_user_recipe(),mapping,coating_cycles=5)
    assert result["simulation_inputs"]["dispensed_volume_ml"]==0.05
    assert result["simulation_inputs"]["solvents"]==[{"solvent_id":"ethanol","volume_fraction":1.0}]
    assert result["rejected_mappings"][0]["reason"]=="binding_must_be_object"


def test_coating_mapper_uses_bounded_output_and_keeps_sources_in_server_record(monkeypatch):
    captured = {}

    def fake_post(url, json, timeout):
        captured.update(json)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"message": {"content": json_text}},
        )

    json_text = json.dumps(_mapping())
    monkeypatch.setattr("app.services.llm.httpx.post", fake_post)
    provider = OllamaProvider(AISettings(provider="ollama", ollama_model="test-model", output_tokens=768))
    provider.map_coating_inputs(_user_recipe())

    assert 384 <= captured["options"]["num_predict"] <= 768
    assert "deterministically recovers named spin RPM/duration pairs" in captured["messages"][0]["content"]
    assert "Do not return bindings for those fields" in captured["messages"][0]["content"]
    assert "so leave missing_inputs empty" in captured["messages"][0]["content"]
    assert "Return compact JSON with keys bindings" in captured["messages"][0]["content"]
    assert all("value" not in binding for binding in json.loads(json_text)["bindings"])
    encoded_record = captured["messages"][1]["content"]
    assert json.loads(encoded_record)["materials"]
    assert encoded_record == json.dumps(json.loads(encoded_record), ensure_ascii=False, separators=(",", ":"))


def test_coating_mapper_rejects_a_truncated_model_response(monkeypatch):
    monkeypatch.setattr(
        "app.services.llm.httpx.post",
        lambda *args, **kwargs: SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"done_reason": "length", "message": {"content": "{}"}},
        ),
    )
    provider = OllamaProvider(AISettings(provider="ollama", ollama_model="test-model"))

    with pytest.raises(LLMUnavailable, match="truncated"):
        provider.map_coating_inputs(_user_recipe())


def test_coating_simulation_workflow_is_recomputed_and_saved_for_topic_analysis(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'coating-run.db'}", connect_args={"check_same_thread": False})
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def get_test_db():
        session = sessions()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = get_test_db
    try:
        db = sessions()
        topic = ResearchTopic(name="Coating persistence test", description="")
        db.add(topic)
        db.flush()
        experiment = Experiment(topic_id=topic.id, code="EXP-COAT-SAVE", name="Coating run", target="film", status="completed")
        db.add(experiment)
        db.flush()
        spin_step = ProcessStep(experiment_id=experiment.id, name="Spin coating", step_type="coating", order_index=1)
        db.add(spin_step)
        db.commit()
        topic_id = topic.id
        experiment_id = experiment.id
        spin_step_id = spin_step.id
        foreign_experiment = Experiment(topic_id=topic.id, code="EXP-COAT-FOREIGN", name="Different run", target="film", status="completed")
        db.add(foreign_experiment)
        db.flush()
        foreign_step = ProcessStep(experiment_id=foreign_experiment.id, name="Spin coating", step_type="coating", order_index=1)
        db.add(foreign_step)
        db.commit()
        foreign_step_id = foreign_step.id
        db.close()

        with TestClient(app) as client:
            response = client.post("/api/simulations/coating/runs", json={
                "experiment_id": experiment_id,
                "inputs": {
                    "property_estimate": {"model_id": "screening-test", "status": "SCREENING_ESTIMATE_SOLUTE_EXCLUDED"},
                    "process_step_ids": {"spin": spin_step_id},
                    "spin": {
                        "substrate_length_mm": 25,
                        "substrate_width_mm": 25,
                        "dispensed_volume_ml": 0.05,
                        "density_kg_m3": 900,
                        "dynamic_viscosity_pa_s": 0.002,
                        "coating_cycles": 5,
                        "spin_program": [{"rpm": 500, "duration_s": 5}, {"rpm": 3000, "duration_s": 30}],
                    },
                    "thermal": {"ambient_temperature_c": 25, "anneal_temperature_c": 130, "ramp_rate_c_min": 0, "hold_time_min": 5},
                },
            })
            assert response.status_code == 201, response.text
            saved = response.json()
            assert saved["status"] == "completed"
            assert saved["model_id"] == "coating.process-chain.v1"
            assert saved["process_step_id"] == spin_step_id
            assert saved["results"]["source_type"] == "SIMULATION"
            assert saved["results"]["input_property_estimate"]["status"] == "SCREENING_ESTIMATE_SOLUTE_EXCLUDED"
            assert [stage["tool_id"] for stage in saved["results"]["stages"]] == [
                "coating.spin.ebp.v1", "coating.thermal.profile.v1",
            ]
            assert saved["results"]["stages"][0]["process_step_id"] == spin_step_id
            history = client.get(f"/api/analysis/simulation-runs?topic_id={topic_id}")
            assert history.status_code == 200
            assert history.json()[0]["id"] == saved["id"]
            assert history.json()[0]["experiment_id"] == experiment_id
            mismatched = client.post("/api/simulations/coating/runs", json={
                "experiment_id": experiment_id,
                "inputs": {
                    "process_step_ids": {"spin": foreign_step_id},
                    "spin": {
                        "substrate_length_mm": 25,
                        "substrate_width_mm": 25,
                        "dispensed_volume_ml": 0.05,
                        "density_kg_m3": 900,
                        "dynamic_viscosity_pa_s": 0.002,
                        "spin_program": [{"rpm": 500, "duration_s": 5}],
                    },
                },
            })
            assert mismatched.status_code == 422
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
