import json
from types import SimpleNamespace

import pytest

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
    model_omitted_dry_time = {**_mapping(), "bindings": [item for item in _mapping()["bindings"] if item["target"] != "drying_duration_s"]}
    recovered = apply_gemma_coating_map(_user_recipe(), model_omitted_dry_time, coating_cycles=5)
    assert recovered["simulation_inputs"]["drying_duration_s"] == 300.0
    assert recovered["provenance"]["drying_duration_s"]["mapping"] == "saved_record_label_fallback"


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
    assert all("value" not in binding for binding in json.loads(json_text)["bindings"])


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
