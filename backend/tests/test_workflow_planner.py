from unittest.mock import patch

from app.services.tool_registry import RuleBasedDecisionPolicy, ScientificStateBuilder
from app.services.workflow_planner import plan_workflow


def _record():
    return {"id": 7, "topic_id": 3, "demo": False, "status": "planned", "steps": [], "materials": [], "results": []}


def test_goal_without_measurement_requests_original_data_without_fake_execution():
    plan = plan_workflow(goal="XRD 회절 피크 분석", record=_record(), analysis_runs=[])
    assert plan["action"] == "REQUEST_DATA"
    assert not plan["executable"]
    assert "XRD 원본 회절 파일" in plan["missing_inputs"]
    assert plan["nodes"] == []


def test_planner_reuses_one_scientific_state_and_decision_build():
    original_choose = RuleBasedDecisionPolicy.choose
    with patch("app.services.tool_registry.ScientificStateBuilder.build",
               wraps=ScientificStateBuilder.build) as build_state, \
         patch.object(RuleBasedDecisionPolicy, "choose", autospec=True,
                      side_effect=original_choose) as choose:
        plan = plan_workflow(goal="XRD 회절 피크 분석", record=_record(), analysis_runs=[])

    assert build_state.call_count == 1
    assert choose.call_count == 1
    assert plan["scientific_state"]["experiment_id"] == 7
    assert plan["action"] == "REQUEST_DATA"


def test_pending_xrd_file_generates_existing_worker_dag():
    run = {"id": 11, "modality": "xrd", "analysis_status": "pending", "demo": False,
           "result": {"provenance": {"parameters": {"xrd_x_unit": "2theta_deg"}}}}
    plan = plan_workflow(goal="XRD 피크 분석", record=_record(), analysis_runs=[run])
    assert plan["action"] == "RUN_ANALYSIS"
    assert plan["executable"]
    assert [node["tool_id"] for node in plan["nodes"]] == ["experiment.data_quality.v1", "xrd.local_peaks.v1"]
    assert plan["nodes"][1]["depends_on"] == ["validate_record"]
    assert plan["nodes"][1]["inputs"]["analysis_run_id"] == 11


def test_afm_plan_requests_missing_calibration_instead_of_guessing():
    run = {"id": 12, "modality": "afm", "analysis_status": "pending", "demo": False, "result": {}}
    plan = plan_workflow(goal="AFM roughness 거칠기", record=_record(), analysis_runs=[run])
    assert plan["action"] == "REQUEST_DATA"
    assert not plan["executable"]
    assert "AFM 높이 축 단위" in plan["missing_inputs"]


def test_phreeqc_plan_requests_chemical_totals_not_recipe_guess():
    plan = plan_workflow(goal="PHREEQC 수용액 화학종 평형 계산", record=_record(), analysis_runs=[])
    assert plan["action"] == "REQUEST_DATA"
    assert plan["approval_required"]
    assert not plan["executable"]
    assert any("원소별" in value for value in plan["missing_inputs"])


def test_phreeqc_plan_requires_review_then_builds_approved_dag():
    inputs={"temperature_c":25,"pH":8.3,"totals_molal":{"Ca":0.001,"C(4)":0.001},"phases":["Calcite"]}
    pending=plan_workflow(goal="PHREEQC 수용액 평형 계산",record=_record(),analysis_runs=[],simulation_inputs=inputs)
    assert pending["action"]=="REQUIRES_REVIEW"
    assert not pending["executable"]
    assert pending["nodes"][1]["tool_id"]=="phreeqc.aqueous_equilibrium.v1"
    approved=plan_workflow(goal="PHREEQC 수용액 평형 계산",record=_record(),analysis_runs=[],simulation_inputs=inputs,approval_confirmed=True)
    assert approved["action"]=="RUN_SIMULATION"
    assert approved["executable"]
    assert approved["nodes"][1]["inputs"]["inputs"]==inputs


def test_phreeqc_planner_abstains_on_unavailable_database_or_unsupported_species():
    inputs={"temperature_c":25,"pH":8,"totals_molal":{"Ca":0.001},"phases":[]}
    unsupported_db=plan_workflow(goal="PHREEQC equilibrium",record=_record(),analysis_runs=[],simulation_inputs=inputs,database_identifier="unsupported.dat")
    unsupported_species=plan_workflow(goal="PHREEQC equilibrium",record=_record(),analysis_runs=[],simulation_inputs={**inputs,"totals_molal":{"Xx":1}})
    assert unsupported_db["action"]=="ABSTAIN"
    assert unsupported_species["action"]=="ABSTAIN"


def test_phreeqc_planner_builds_explicit_pH_sweep_tool():
    inputs={"temperature_c":25,"totals_molal":{"Ca":0.001,"C(4)":0.001},"phases":["Calcite"],
        "pH_min":6,"pH_max":10,"points":5}
    plan=plan_workflow(goal="PHREEQC pH sweep 수용액",record=_record(),analysis_runs=[],simulation_inputs=inputs,approval_confirmed=True)
    assert plan["action"]=="RUN_SIMULATION"
    assert plan["nodes"][1]["tool_id"]=="phreeqc.aqueous_sweep.v1"


def test_phreeqc_planner_surfaces_matching_completed_result_without_reexecution():
    from app.services.simulation.cache import phreeqc_cache_identity
    from app.services.tool_adapters import PHREEQCAdapter
    from app.services.tool_registry import ToolRegistry
    inputs=PHREEQCAdapter().validate_inputs({"temperature_c":25,"pH":8,"totals_molal":{"Ca":0.001},"phases":[]})
    tool=ToolRegistry().get("phreeqc.aqueous_equilibrium.v1")
    key,_=phreeqc_cache_identity(tool_id=tool.tool_id,tool_version=tool.version,topic_id=3,experiment_id=7,process_step_id=None,parameters=inputs)
    plan=plan_workflow(goal="PHREEQC aqueous speciation",record=_record(),analysis_runs=[],simulation_inputs=inputs,
        simulation_runs=[{"id":42,"status":"completed","idempotency_key":key}])
    assert plan["action"]=="REVIEW_RESULT"
    assert plan["existing_result_id"]==42
    assert plan["nodes"]==[] and not plan["executable"]


def test_unapproved_cfd_goal_abstains():
    plan = plan_workflow(goal="OpenFOAM CFD 유동 해석", record=_record(), analysis_runs=[])
    assert plan["action"] == "ABSTAIN"
    assert not plan["executable"]
    assert plan["nodes"] == []


def test_validation_goal_builds_read_only_data_quality_dag():
    plan = plan_workflow(goal="검증하고 누락 단위 확인", record=_record(), analysis_runs=[])
    assert plan["action"] == "RUN_DATA_VALIDATION"
    assert plan["executable"]
    assert plan["nodes"][0]["tool_id"] == "experiment.data_quality.v1"


def test_explanation_goal_does_not_schedule_analysis_or_simulation():
    plan = plan_workflow(goal="기록된 결과 설명해줘", record=_record(), analysis_runs=[])
    assert plan["action"] == "GENERATE_EXPLANATION"
    assert not plan["executable"]
    assert plan["nodes"] == []


def test_coating_plan_links_spin_wet_film_output_to_drying_and_withholds_missing_stages():
    spin={"substrate_length_mm":25,"substrate_width_mm":25,"dispensed_volume_ml":0.05,
        "density_kg_m3":850,"dynamic_viscosity_pa_s":0.002,"coating_cycles":2,
        "spin_program":[{"rpm":500,"duration_s":5},{"rpm":3000,"duration_s":30}]}
    drying={"solids_volume_fraction":0.04,"solid_molar_volume_m3_mol":0.0001,
        "solvents":[{"solvent_id":"ethanol","volume_fraction":1}],"temperature_c":25,
        "mass_transfer_m_s":0.001,"duration_s":120}
    thermal={"ambient_temperature_c":25,"anneal_temperature_c":130,"ramp_rate_c_min":0,"hold_time_min":5}
    plan=plan_workflow(goal="spin coating then film drying",record=_record(),analysis_runs=[],
        simulation_inputs={"spin":spin,"drying":drying,"thermal":thermal})
    assert plan["action"]=="RUN_SIMULATION" and plan["executable"]
    assert [node["tool_id"] for node in plan["nodes"]]==[
        "experiment.data_quality.v1","coating.spin.ebp.v1","coating.drying.solvent.v1","coating.thermal.profile.v1"]
    ref=plan["nodes"][2]["inputs"]["inputs"]["wet_thickness_um"]["$ref"]
    assert ref=={"node":"spin_coating","path":"results.end_of_spin_wet_thickness_um",
        "unit":"um","meaning":"end-of-spin wet-film thickness"}
    assert plan["nodes"][3]["depends_on"]==["film_drying"]

    partial=plan_workflow(goal="스핀 코팅 후 박막 건조",record=_record(),analysis_runs=[],
        simulation_inputs={"spin":spin,"drying":{"temperature_c":25}})
    assert partial["nodes"][-1]["tool_id"]=="coating.spin.ebp.v1"
    assert not any(node["tool_id"]=="coating.drying.solvent.v1" for node in partial["nodes"])
    assert any("solvents" in item for item in partial["missing_inputs"])


def test_combined_coating_and_hydrothermal_goal_preserves_both_process_chains():
    spin={"substrate_length_mm":25,"substrate_width_mm":25,"dispensed_volume_ml":0.05,
        "density_kg_m3":850,"dynamic_viscosity_pa_s":0.002,"coating_cycles":2,
        "spin_program":[{"rpm":500,"duration_s":5},{"rpm":3000,"duration_s":30}]}
    drying={"solids_volume_fraction":0.04,"solid_molar_volume_m3_mol":0.0001,
        "solvents":[{"solvent_id":"ethanol","volume_fraction":1}],"temperature_c":25,
        "mass_transfer_m_s":0.001,"duration_s":120}
    thermal={"ambient_temperature_c":25,"anneal_temperature_c":130,"ramp_rate_c_min":0,"hold_time_min":5}
    plan=plan_workflow(goal="spin coating, film drying and hydrothermal growth",record=_record(),analysis_runs=[],
        simulation_inputs={"spin":spin,"drying":drying,"thermal":thermal,
            "hydrothermal":{"temperature_c":90,"hold_time_h":2}})

    assert plan["action"]=="RUN_SIMULATION" and plan["executable"]
    assert [node["tool_id"] for node in plan["nodes"]]==[
        "experiment.data_quality.v1","coating.spin.ebp.v1","coating.drying.solvent.v1",
        "coating.thermal.profile.v1","hydrothermal.water_state.v1"]
    assert plan["nodes"][2]["inputs"]["inputs"]["wet_thickness_um"]["$ref"]["node"]=="spin_coating"
    assert plan["nodes"][3]["depends_on"]==["film_drying"]
    assert plan["nodes"][4]["depends_on"]==["thermal_profile"]
    assert any("수열 성장·수율을 계산하는 도구는 아직 연결되지 않았습니다" in reason
        for reason in plan["reasons"])


def test_missing_hydrothermal_inputs_do_not_discard_ready_coating_nodes():
    spin={"substrate_length_mm":25,"substrate_width_mm":25,"dispensed_volume_ml":0.05,
        "density_kg_m3":850,"dynamic_viscosity_pa_s":0.002,"coating_cycles":2,
        "spin_program":[{"rpm":500,"duration_s":5},{"rpm":3000,"duration_s":30}]}
    plan=plan_workflow(goal="spin coating then hydrothermal growth",record=_record(),analysis_runs=[],
        simulation_inputs={"spin":spin})

    assert plan["action"]=="RUN_SIMULATION" and plan["executable"]
    assert [node["tool_id"] for node in plan["nodes"]]==[
        "experiment.data_quality.v1","coating.spin.ebp.v1"]
    assert "수열 단계의 온도(°C)와 유지 시간(h 또는 min)" in plan["missing_inputs"]


def test_recorded_solvent_estimate_becomes_a_typed_upstream_simulation():
    from app.services.simulation.solution_properties import (
        estimate_solvent_matrix_properties,
    )

    materials=[{"name":"Ethanol","amount":"20","unit":"mL","role":"solvent"},
        {"name":"MEA","amount":"36","unit":"μL","role":"stabilizer"},
        {"name":"Zinc acetate dihydrate","amount":"0.2223","unit":"g","role":"precursor"}]
    estimate=estimate_solvent_matrix_properties(materials)
    assert estimate and estimate["status"]=="SCREENING_ESTIMATE_SOLUTE_EXCLUDED"
    spin={"substrate_length_mm":25,"substrate_width_mm":25,"dispensed_volume_ml":0.05,
        "density_kg_m3":estimate["density_kg_m3"],"dynamic_viscosity_pa_s":estimate["dynamic_viscosity_pa_s"],
        "coating_cycles":5,"spin_program":[{"rpm":500,"duration_s":5},{"rpm":3000,"duration_s":30}]}
    plan=plan_workflow(goal="spin coating",record={**_record(),"materials":materials},analysis_runs=[],
        simulation_inputs={"spin":spin,"use_recorded_solvent_estimate":True})
    assert plan["action"]=="RUN_SIMULATION" and plan["executable"]
    assert [node["tool_id"] for node in plan["nodes"]]==[
        "experiment.data_quality.v1","coating.solvent.matrix.v1","coating.spin.ebp.v1"]
    spin_node=plan["nodes"][2]
    assert spin_node["depends_on"]==["validate_record","solvent_properties"]
    assert spin_node["inputs"]["inputs"]["density_kg_m3"]["$ref"]["node"]=="solvent_properties"
    assert spin_node["inputs"]["inputs"]["dynamic_viscosity_pa_s"]["$ref"]["unit"]=="Pa·s"

    # 사용자가 물성값을 수정한 경우엔 추정 노드가 그 입력을 덮어쓰지 않는다.
    changed=plan_workflow(goal="spin coating",record={**_record(),"materials":materials},analysis_runs=[],
        simulation_inputs={"spin":{**spin,"density_kg_m3":spin["density_kg_m3"]+1},"use_recorded_solvent_estimate":True})
    assert not any(node["tool_id"]=="coating.solvent.matrix.v1" for node in changed["nodes"])
    assert any("사용자가 수정한 값" in item for item in changed["missing_inputs"])


def test_missing_spin_properties_are_supplied_by_recorded_material_simulation():
    materials=[{"name":"Ethanol","amount":"20","unit":"mL","role":"solvent"},
        {"name":"MEA","amount":"36","unit":"μL","role":"stabilizer"},
        {"name":"Zinc acetate dihydrate","amount":"0.2223","unit":"g","role":"precursor"}]
    spin={"substrate_length_mm":25,"substrate_width_mm":25,"dispensed_volume_ml":0.05,
        "coating_cycles":5,"spin_program":[{"rpm":500,"duration_s":5},{"rpm":3000,"duration_s":30}]}
    plan=plan_workflow(goal="spin coating",record={**_record(),"materials":materials},analysis_runs=[],
        simulation_inputs={"spin":spin})
    assert plan["action"]=="RUN_SIMULATION" and plan["executable"]
    solvent=next(node for node in plan["nodes"] if node["key"]=="solvent_properties")
    spin_node=next(node for node in plan["nodes"] if node["key"]=="spin_coating")
    assert spin_node["depends_on"]==["validate_record","solvent_properties"]
    assert spin_node["inputs"]["inputs"]["density_kg_m3"]["$ref"]["node"]==solvent["key"]
    assert spin_node["inputs"]["inputs"]["dynamic_viscosity_pa_s"]["$ref"]["node"]==solvent["key"]

    # 수동 지정값은 유지하고 비어 있는 항목만 선행 계산 결과에 연결한다.
    partial=plan_workflow(goal="spin coating",record={**_record(),"materials":materials},analysis_runs=[],
        simulation_inputs={"spin":{**spin,"density_kg_m3":900.0}})
    partial_spin=next(node for node in partial["nodes"] if node["key"]=="spin_coating")
    assert partial_spin["inputs"]["inputs"]["density_kg_m3"]==900.0
    assert partial_spin["inputs"]["inputs"]["dynamic_viscosity_pa_s"]["$ref"]["node"]=="solvent_properties"

    unsupported=plan_workflow(goal="spin coating",record={**_record(),"materials":[]},analysis_runs=[],
        simulation_inputs={"spin":spin})
    assert not unsupported["executable"]
    assert any("밀도·점도" in item for item in unsupported["missing_inputs"])


def test_recorded_solvent_estimate_can_feed_magnetic_stir_bar_without_guessing_geometry():
    from app.services.simulation.solution_properties import (
        estimate_solvent_matrix_properties,
    )

    materials=[{"name":"Ethanol","amount":"20","unit":"mL","role":"solvent"},
        {"name":"MEA","amount":"36","unit":"μL","role":"stabilizer"},
        {"name":"Zinc acetate dihydrate","amount":"0.2223","unit":"g","role":"precursor"}]
    estimate=estimate_solvent_matrix_properties(materials)
    spin={"substrate_length_mm":25,"substrate_width_mm":25,"dispensed_volume_ml":0.05,
        "density_kg_m3":estimate["density_kg_m3"],"dynamic_viscosity_pa_s":estimate["dynamic_viscosity_pa_s"],
        "coating_cycles":5,"spin_program":[{"rpm":500,"duration_s":5},{"rpm":3000,"duration_s":30}]}
    stir_bar={"bar_length_mm":25,"bar_diameter_mm":8,"rpm":500,
        "liquid_density_kg_m3":estimate["density_kg_m3"],"dynamic_viscosity_pa_s":estimate["dynamic_viscosity_pa_s"]}
    plan=plan_workflow(goal="spin coating and stir-bar descriptors",record={**_record(),"materials":materials},analysis_runs=[],
        simulation_inputs={"spin":spin,"stir_bar":stir_bar,"use_recorded_solvent_estimate":True})
    stir=next(node for node in plan["nodes"] if node["tool_id"]=="mixing.magnetic_stir_bar.v1")
    assert stir["depends_on"]==["validate_record","solvent_properties"]
    assert stir["inputs"]["inputs"]["liquid_density_kg_m3"]["$ref"]=={
        "node":"solvent_properties","path":"properties.density_kg_m3","unit":"kg/m3",
        "meaning":"screening solvent matrix density"}
    assert stir["inputs"]["inputs"]["dynamic_viscosity_pa_s"]["$ref"]["node"]=="solvent_properties"

    # 코팅 물성을 연구자가 조정해도, 교반의 누락 물성은 별도 추정·연결할 수 있다.
    independent=plan_workflow(goal="spin coating and stir-bar descriptors",record={**_record(),"materials":materials},analysis_runs=[],
        simulation_inputs={"spin":{**spin,"density_kg_m3":spin["density_kg_m3"]+20},"stir_bar":stir_bar,
            "use_recorded_solvent_estimate_for_stirring":True})
    independent_stir=next(node for node in independent["nodes"] if node["tool_id"]=="mixing.magnetic_stir_bar.v1")
    independent_spin=next(node for node in independent["nodes"] if node["tool_id"]=="coating.spin.ebp.v1")
    assert independent_spin["inputs"]["inputs"]["density_kg_m3"]==spin["density_kg_m3"]+20
    assert independent_stir["inputs"]["inputs"]["liquid_density_kg_m3"]["$ref"]["node"]=="solvent_properties"

    # 기록된 바 치수나 RPM이 없으면 생성된 stir-bar 단계에 임의값을 채우지 않는다.
    no_bar=plan_workflow(goal="spin coating",record={**_record(),"materials":materials},analysis_runs=[],
        simulation_inputs={"spin":spin,"use_recorded_solvent_estimate":True})
    assert not any(node["tool_id"]=="mixing.magnetic_stir_bar.v1" for node in no_bar["nodes"])

    stale=plan_workflow(goal="spin coating and stir-bar descriptors",record={**_record(),"materials":materials},analysis_runs=[],
        simulation_inputs={"spin":spin,"stir_bar":{**stir_bar,"liquid_density_kg_m3":stir_bar["liquid_density_kg_m3"]+50},
            "use_recorded_solvent_estimate_for_stirring":True})
    assert not any(node["tool_id"]=="mixing.magnetic_stir_bar.v1" for node in stale["nodes"])
    assert any("서버 재계산값과 일치하지 않아" in item for item in stale["missing_inputs"])
