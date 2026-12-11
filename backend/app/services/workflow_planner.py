"""Conservative research-goal to durable-DAG planning.

Planning never fabricates measurements or authorizes external/chemical runs.
The returned nodes use the existing allowlisted Worker tool IDs.
"""
from __future__ import annotations

import math

from app.services.tool_registry import goal_contains_acronym, recommend_tools


def _plan_coating_process(inputs: dict, materials: list[dict] | None = None) -> tuple[list[dict], list[str], list[str]]:
    """기록 재료의 명시적 screening 추정과 입력된 코팅 단계만 DAG로 구성한다."""
    from app.services.tool_adapters import ProcessSimulationAdapter

    process_steps=inputs.get("process_step_ids") or {}
    spin=inputs.get("spin")
    stir_bar=inputs.get("stir_bar")
    if not isinstance(spin,dict):
        return [],["스핀 코팅 입력 묶음이 필요합니다."],[]
    nodes=[{"key":"validate_record","tool_id":"experiment.data_quality.v1","depends_on":[],"inputs":{}}]
    missing=[]
    spin_inputs=dict(spin)
    spin_dependencies=["validate_record"]
    solvent_estimate_linked_for_stirring=False
    spin_required=ProcessSimulationAdapter.REQUIRED["coating.spin.ebp.v1"]
    spin_base_missing=spin_required-{"density_kg_m3","dynamic_viscosity_pa_s"}-spin_inputs.keys()
    if spin_base_missing:
        return [],[f"스핀 코팅 입력: {key}" for key in sorted(spin_base_missing)],[]
    spin_properties_missing={"density_kg_m3","dynamic_viscosity_pa_s"}-spin_inputs.keys()
    stir_properties_missing=({"liquid_density_kg_m3","dynamic_viscosity_pa_s"}-stir_bar.keys()
        if isinstance(stir_bar,dict) else set())
    estimate_for_spin=(inputs.get("use_recorded_solvent_estimate") is True or bool(spin_properties_missing))
    estimate_for_stirring=isinstance(stir_bar,dict) and (inputs.get("use_recorded_solvent_estimate_for_stirring") is True
        or inputs.get("use_recorded_solvent_estimate") is True or bool(stir_properties_missing))
    spin_auto_properties=False
    stir_auto_properties=False
    if estimate_for_spin or estimate_for_stirring:
        # 클라이언트가 보낸 수치나 추정 결과는 신뢰하지 않고, 저장된 재료에서 서버가 다시 계산한다.
        from app.services.simulation.solution_properties import (
            estimate_solvent_matrix_properties,
        )
        estimate=estimate_solvent_matrix_properties(materials or [],25.0)
        spin_matches=bool(estimate) and all(
            isinstance(spin.get(key),(int,float)) and not isinstance(spin.get(key),bool)
            and math.isclose(float(spin[key]),float(estimate[key]),rel_tol=1e-8,abs_tol=1e-12)
            for key in ("density_kg_m3","dynamic_viscosity_pa_s"))
        stir_matches=bool(estimate and isinstance(stir_bar,dict)) and all(
            isinstance(stir_bar.get(key),(int,float)) and not isinstance(stir_bar.get(key),bool)
            and math.isclose(float(stir_bar[key]),float(estimate[source_key]),rel_tol=1e-8,abs_tol=1e-12)
            for key,source_key in (("liquid_density_kg_m3","density_kg_m3"),
                                   ("dynamic_viscosity_pa_s","dynamic_viscosity_pa_s")))
        if estimate_for_spin and spin_properties_missing and estimate:
            spin_auto_properties=True
            for key,source_key,unit,meaning in (
                ("density_kg_m3","density_kg_m3","kg/m3","screening solvent matrix density"),
                ("dynamic_viscosity_pa_s","dynamic_viscosity_pa_s","Pa·s","screening solvent matrix dynamic viscosity")):
                if key not in spin_inputs:
                    spin_inputs[key]={"$ref":{"node":"solvent_properties","path":"properties."+source_key,
                        "unit":unit,"meaning":meaning}}
        elif estimate_for_spin and spin_matches:
            for key,unit,meaning in (("density_kg_m3","kg/m3","screening solvent matrix density"),
                                      ("dynamic_viscosity_pa_s","Pa·s","screening solvent matrix dynamic viscosity")):
                spin_inputs[key]={"$ref":{"node":"solvent_properties","path":"properties."+key,
                    "unit":unit,"meaning":meaning}}
        elif estimate_for_spin and not spin_matches and not spin_properties_missing:
            missing.append("코팅 물성은 사용자가 수정한 값을 유지해 자동 추정 연결을 보류했습니다.")
        if estimate_for_stirring and stir_properties_missing and estimate:
            stir_auto_properties=True
        elif estimate_for_stirring and not stir_matches and not stir_properties_missing:
            missing.append("교반 용액 물성이 저장 재료의 서버 재계산값과 일치하지 않아 자동 연결을 보류했습니다.")
        if spin_auto_properties or (estimate_for_spin and spin_matches) or stir_auto_properties or (estimate_for_stirring and stir_matches):
            nodes.append({"key":"solvent_properties","tool_id":"coating.solvent.matrix.v1",
                "depends_on":["validate_record"],"inputs":{"inputs":{"temperature_c":25.0}}})
        if spin_auto_properties or (estimate_for_spin and spin_matches):
            spin_dependencies=["validate_record","solvent_properties"]
        if stir_auto_properties:
            for key,source_key,unit,meaning in (
                ("liquid_density_kg_m3","density_kg_m3","kg/m3","screening solvent matrix density"),
                ("dynamic_viscosity_pa_s","dynamic_viscosity_pa_s","Pa·s","screening solvent matrix dynamic viscosity")):
                if key not in stir_bar:
                    stir_bar[key]={"$ref":{"node":"solvent_properties","path":"properties."+source_key,
                        "unit":unit,"meaning":meaning}}
        solvent_estimate_linked_for_stirring=stir_auto_properties or (estimate_for_stirring and stir_matches)
        # 계산값을 입력하겠다고 한 소비처에서 재검산 결과가 달라지면 그 노드는 실행하지 않는다.
        if estimate_for_stirring and not stir_matches and not stir_auto_properties:
            stir_bar=None
        if (spin_properties_missing and not spin_auto_properties):
            return [],["코팅 밀도·점도는 저장 재료에서 추정할 수 없습니다. 지원 용매 재료를 기록하거나 물성을 입력하세요."],[]
        if isinstance(stir_bar,dict) and stir_properties_missing and not stir_auto_properties:
            missing.append("교반 용액 밀도·점도는 저장 재료에서 추정할 수 없습니다. 지원 용매 재료를 기록하거나 물성을 입력하세요.")
    try:
        ProcessSimulationAdapter("coating.spin.ebp.v1").validate_inputs(spin_inputs)
    except (TypeError,ValueError) as exc:
        return [],[str(exc)],[]
    nodes.append({"key":"spin_coating","tool_id":"coating.spin.ebp.v1","depends_on":spin_dependencies,
        "inputs":{"inputs":spin_inputs,"process_step_id":process_steps.get("spin")}})
    drying=inputs.get("drying")
    if drying is not None:
        required=ProcessSimulationAdapter.REQUIRED["coating.drying.solvent.v1"]-{"wet_thickness_um"}
        absent=required-set(drying if isinstance(drying,dict) else {})
        missing.extend(f"건조 시뮬레이션 입력: {key}" for key in sorted(absent))
        if isinstance(drying,dict) and not absent:
            linked={**drying,"wet_thickness_um":{"$ref":{"node":"spin_coating",
                "path":"results.end_of_spin_wet_thickness_um","unit":"um",
                "meaning":"end-of-spin wet-film thickness"}}}
            try:
                ProcessSimulationAdapter("coating.drying.solvent.v1").validate_inputs(linked)
            except (TypeError,ValueError) as exc:
                missing.append(f"건조 입력 확인: {exc}")
            else:
                nodes.append({"key":"film_drying","tool_id":"coating.drying.solvent.v1","depends_on":["spin_coating"],
                    "inputs":{"inputs":linked,"process_step_id":process_steps.get("drying")}})

    thermal=inputs.get("thermal")
    if thermal is not None:
        required=ProcessSimulationAdapter.REQUIRED["coating.thermal.profile.v1"]
        absent=required-set(thermal if isinstance(thermal,dict) else {})
        missing.extend(f"열처리 프로파일 입력: {key}" for key in sorted(absent))
        if isinstance(thermal,dict) and not absent:
            try:
                ProcessSimulationAdapter("coating.thermal.profile.v1").validate_inputs(thermal)
            except (TypeError,ValueError) as exc:
                missing.append(f"열처리 입력 확인: {exc}")
            else:
                previous_stage="film_drying" if any(node["key"]=="film_drying" for node in nodes) else "spin_coating"
                nodes.append({"key":"thermal_profile","tool_id":"coating.thermal.profile.v1","depends_on":[previous_stage],
                    "inputs":{"inputs":thermal,"process_step_id":process_steps.get("thermal")}})

    if stir_bar is not None:
        try:
            ProcessSimulationAdapter("mixing.magnetic_stir_bar.v1").validate_inputs(stir_bar)
        except (TypeError,ValueError) as exc:
            missing.append(f"마그네틱 교반 지표 입력 확인: {exc}")
        else:
            stir_inputs=dict(stir_bar)
            stir_dependencies=["validate_record"]
            if solvent_estimate_linked_for_stirring:
                stir_dependencies.append("solvent_properties")
            if solvent_estimate_linked_for_stirring and not stir_auto_properties:
                for key,source_key,unit,meaning in (
                    ("liquid_density_kg_m3","density_kg_m3","kg/m3","screening solvent matrix density"),
                    ("dynamic_viscosity_pa_s","dynamic_viscosity_pa_s","Pa·s","screening solvent matrix dynamic viscosity")):
                    stir_inputs[key]={"$ref":{"node":"solvent_properties","path":"properties."+source_key,
                        "unit":unit,"meaning":meaning}}
            nodes.append({"key":"magnetic_stir_bar","tool_id":"mixing.magnetic_stir_bar.v1",
                "depends_on":stir_dependencies,
                "inputs":{"inputs":stir_inputs,"process_step_id":process_steps.get("stirring")}})
    reasons=["코팅·교반에 밀도 또는 점도가 빠졌다면 저장 재료에서 지원 용매 혼합 물성을 계산해 typed DAG 선행 노드로 전달합니다. 스핀 종료 습윤막도 건조 모델로 전달합니다."]
    if missing: reasons.append("값이 없는 후속 단계는 보류하고 실행 가능한 공정 단계만 계획했습니다.")
    return nodes,missing,reasons


def _action(decision: dict) -> str:
    return decision.get("action") or "ABSTAIN"


def plan_workflow(*, goal: str, record: dict, analysis_runs: list[dict],
                  openfoam_installed: bool = False,
                  openfoam_template_available: bool = False,
                  simulation_inputs: dict | None = None,
                  simulation_runs: list[dict] | None = None,
                  database_identifier: str = "phreeqc.dat",
                  process_step_id: int | None = None,
                  approval_confirmed: bool = False) -> dict:
    # 추천 API가 이미 만든 동일한 상태와 JEV baseline 결정을 재사용해
    # 한 번의 계획 요청에서 record 전체를 두 차례 순회하지 않는다.
    recommendation_data = recommend_tools(
        record, analysis_runs, goal=goal, openfoam_installed=openfoam_installed,
        openfoam_template_available=openfoam_template_available)
    state = recommendation_data["state"]
    recommendations = recommendation_data["recommendations"]
    decision = recommendation_data["decision"]
    selected_id = decision.get("tool_id")
    selected = next((item for item in recommendations if item["tool_id"] == selected_id), None)
    action = _action(decision)
    nodes: list[dict] = []
    missing: list[str] = []
    reasons = [decision.get("reason", "")]
    approval_required = False
    executable = False
    existing_result_id = None

    goal_text = goal.casefold()
    if any(term in goal_text for term in ("explain", "설명해", "설명 생성", "해석해줘")):
        action = "GENERATE_EXPLANATION"
        reasons = ["기록된 결과와 출처만 설명 대상으로 전달합니다. 새 분석·시뮬레이션 수치나 근거는 생성하지 않습니다."]
        nodes = []
        selected_id = None
        selected = None
    is_coating_workflow=any(term in goal_text for term in ("coating", "spin coat", "thin film", "코팅", "박막"))
    coating_workflow_planned=False
    if action!="GENERATE_EXPLANATION" and is_coating_workflow:
        coating_workflow_planned=True
        if not simulation_inputs:
            action="REQUEST_DATA"
            missing=["공정 기록에서 연결한 스핀 코팅 입력과 실행할 후속 단계의 조건"]
            reasons=["기록되지 않은 기판 크기·용액 물성·용매 조성·승온 조건은 추정하지 않습니다."]
        else:
            nodes,missing,reasons=_plan_coating_process(simulation_inputs,record.get("materials",[]))
            if nodes:
                selected_id="coating.spin.ebp.v1"
                action="RUN_SIMULATION"
                executable=True
            else:
                action="REQUEST_DATA"
                reasons=reasons or ["스핀 코팅 입력이 실행 계약을 통과하지 못했습니다."]
    is_hydrothermal_goal=any(term in goal_text for term in ("hydrothermal", "autoclave", "solvothermal", "수열", "오토클레이브"))
    hydrothermal_workflow_planned=False
    if action!="GENERATE_EXPLANATION" and is_hydrothermal_goal:
        hydrothermal_workflow_planned=True
        raw_values=(simulation_inputs or {}).get("hydrothermal")
        values=dict(raw_values) if isinstance(raw_values,dict) else {}
        if not values:
            # 명시적인 수열 단계의 온도·유지 시간만 단위 변환해 사용한다.
            # 공정 기록에 없는 충전율이나 반응 압력은 추정하지 않는다.
            from app.services.tool_registry import _number_with_unit
            candidate_steps=[]
            for step in record.get("steps", []):
                step_name=str(step.get("name", "")).casefold()
                if not any(term in step_name for term in ("hydrothermal", "autoclave", "solvothermal", "수열", "오토클레이브")):
                    continue
                temperature=None
                hold_time=None
                for variable in step.get("variables", []):
                    name=str(variable.get("name", "")).casefold()
                    unit=str(variable.get("unit") or "").casefold().replace("°", "deg")
                    numeric=_number_with_unit(variable.get("value"), unit)
                    if numeric is None:
                        continue
                    if any(token in name for token in ("temperature", "temp", "온도")) and unit in {"degc", "c", "k", "degk", "kelvin"}:
                        temperature=numeric-273.15 if unit in {"k", "degk", "kelvin"} else numeric
                    if any(token in name for token in ("hold", "duration", "growth_time", "유지", "반응 시간")) and unit in {"h", "hr", "hour", "hours", "min", "minute", "minutes"}:
                        hold_time=numeric/60 if unit in {"min", "minute", "minutes"} else numeric
                if temperature is not None and hold_time is not None:
                    candidate_steps.append((step.get("id"), temperature, hold_time))
            if len(candidate_steps)==1:
                step_id,temperature,hold_time=candidate_steps[0]
                values={"temperature_c":temperature,"hold_time_h":hold_time}
                if step_id is not None:
                    process_step_id=step_id
        if not values:
            missing.append("수열 단계의 온도(°C)와 유지 시간(h 또는 min)")
            reasons.append("수열합성 입력은 해당 공정 기록에서 명확히 식별할 때만 자동 연결합니다. 충전율은 선택값이며, 반응 압력·용기 안전 등급은 이 계산으로 판단하지 않습니다.")
            action = "RUN_SIMULATION" if executable and nodes else "REQUEST_DATA"
        else:
            from app.services.tool_adapters import ProcessSimulationAdapter
            try:
                ProcessSimulationAdapter("hydrothermal.water_state.v1").validate_inputs(values)
            except (TypeError,ValueError) as exc:
                missing.append(str(exc))
                reasons.append("수열 물 상태 계산 입력이 범위·형식 검증을 통과하지 못했습니다.")
                action = "RUN_SIMULATION" if executable and nodes else "REQUEST_DATA"
            else:
                # 서로 다른 공정 계산은 앞 노드를 덮어쓰지 않고 같은 DAG에 보존한다.
                # 공정 순서는 의존성으로 표현하되, 압력 참고값을 성장 예측으로 오해하지 않는다.
                previous_node = nodes[-1]["key"] if nodes else None
                nodes.append({"key":"hydrothermal_water_state","tool_id":"hydrothermal.water_state.v1",
                    "depends_on":[previous_node] if previous_node else [],
                    "inputs":{"inputs":values,"process_step_id":process_step_id}})
                if not selected_id:
                    selected_id="hydrothermal.water_state.v1"
                action="RUN_SIMULATION"
                executable=True
                reasons.append("IAPWS-IF97 순수 물 포화압 참고 계산을 공정 단계에 연결합니다. 이는 반응기 설계압력이나 성장 결과 예측이 아닙니다.")
                if coating_workflow_planned:
                    reasons.append("코팅 계산 뒤 수열 참고 계산을 순서대로 배치했습니다. 수열 성장·수율을 계산하는 도구는 아직 연결되지 않았습니다.")
    requested_modality = ("xrd" if goal_contains_acronym(goal_text, "xrd") or any(term in goal_text for term in ("diffraction", "회절", "결정상")) else
                          "afm" if goal_contains_acronym(goal_text, "afm") or any(term in goal_text for term in ("roughness", "거칠기")) else
                          "microscopy" if goal_contains_acronym(goal_text, "sem") or goal_contains_acronym(goal_text, "tem") or any(term in goal_text for term in ("microscopy", "현미경", "입자")) else None)
    # MISSING_INPUT is expected for an uploaded-but-pending source. Resolve its
    # allowlisted tool from the goal so the planner can build a gated DAG.
    if action != "GENERATE_EXPLANATION" and requested_modality and action in {"REQUEST_DATA", "ABSTAIN"}:
        selected_id = {"xrd": "xrd.local_peaks.v1", "afm": "afm.plane_level_roughness.v1",
                       "microscopy": "microscopy.otsu_components.v1"}[requested_modality]
        selected = next((item for item in recommendations if item["tool_id"] == selected_id), None)
    is_phreeqc_goal = any(term in goal_text for term in ("phreeqc", "speciation", "equilibrium", "수용액", "화학종", "포화"))
    if action != "GENERATE_EXPLANATION" and is_phreeqc_goal and not selected_id:
        selected_id = "phreeqc.aqueous_equilibrium.v1"
        selected = next((item for item in recommendations if item["tool_id"] == selected_id), None)
    if coating_workflow_planned or hydrothermal_workflow_planned:
        pass
    elif action == "RUN_DATA_VALIDATION" and selected_id == "experiment.data_quality.v1":
        nodes = [{"key": "validate_record", "tool_id": "experiment.data_quality.v1", "depends_on": [], "inputs": {}}]
        executable = True
    elif selected_id and selected_id.startswith(("xrd.", "afm.", "microscopy.")):
        modality = "xrd" if selected_id.startswith("xrd.") else "afm" if selected_id.startswith("afm.") else None
        eligible = [item for item in analysis_runs if (not modality or str(item.get("modality", "")).lower() == modality)
                    and (modality is not None or str(item.get("modality", "")).lower() in {"sem", "tem"})
                    and not item.get("demo")]
        pending = [item for item in eligible if item.get("analysis_status") not in {"completed", "COMPLETED"}]
        completed = [item for item in eligible if item.get("analysis_status") in {"completed", "COMPLETED"}]
        if pending:
            run = pending[-1]
            result = run.get("result") or {}
            provenance = result.get("provenance") or {}
            settings = provenance.get("parameters") or {}
            if modality == "xrd" and settings.get("xrd_x_unit") not in {"2theta_deg", "d_angstrom", "q_angstrom^-1"}:
                missing.append("XRD 원본 x축 단위(2θ°, d-spacing Å 또는 q Å⁻¹)")
            if modality in {"sem", "tem"} and not settings.get("pixel_size_nm"):
                missing.append("SEM/TEM 이미지의 교정된 픽셀 크기(nm/px)")
            if modality == "afm" and not settings.get("afm_height_unit"):
                missing.append("AFM 높이 축 단위")
            tool = {"xrd": "xrd.local_peaks.v1", "afm": "afm.plane_level_roughness.v1"}.get(modality, "microscopy.otsu_components.v1")
            nodes = [
                {"key": "validate_record", "tool_id": "experiment.data_quality.v1", "depends_on": [], "inputs": {}},
                {"key": "analyze_measurement", "tool_id": tool, "depends_on": ["validate_record"],
                 "inputs": {"analysis_run_id": run["id"], "settings": settings}},
            ]
            if not missing:
                action = "RUN_ANALYSIS"
                executable = True
                reasons.append("업로드된 원본 분석 파일과 기록된 장비 설정을 연결해 기존 Worker 분석 DAG를 구성했습니다.")
        elif completed:
            action = "REVIEW_RESULT"
            reasons = ["요청한 모달리티의 계산 결과가 이미 있습니다. 기존 결과와 출처를 연구자가 검토하도록 보류합니다."]
            nodes = []
        else:
            action = "REQUEST_DATA"
            missing.append({"xrd": "XRD 원본 회절 파일", "afm": "교정된 AFM 높이맵 원본 파일"}.get(modality, "교정 정보가 포함된 SEM/TEM 원본 이미지"))
            nodes = []
            reasons = ["Topic과 실험 범위에서 사용 가능한 비데모 원본 측정 실행을 찾지 못했습니다. 파일을 먼저 등록해야 합니다."]
    elif action != "GENERATE_EXPLANATION" and (bool(selected_id and selected_id.startswith("phreeqc.")) or is_phreeqc_goal):
        # PHREEQC inputs are supplied explicitly in analytical molality; never
        # derive dissolved totals or charge balance from a recipe.
        approval_required = True
        if database_identifier != "phreeqc.dat":
            action = "ABSTAIN"
            missing = [f"지원하지 않는 PHREEQC 데이터베이스: {database_identifier}"]
            reasons = ["현재 실행 adapter는 phreeqc.dat만 지원합니다. 다른 데이터베이스를 자동 대체하지 않습니다."]
        elif not simulation_inputs:
            action = "REQUEST_DATA"
            missing = ["분석 총량(totals_molal; 원소별 mol/kgw)", "고정 pH", "온도(°C)", "비교할 고체상 목록(선택)"]
            reasons = ["기록된 시약 투입량만으로 용존 원소 총량·용해율·전하 균형을 추정하지 않습니다."]
        else:
            from app.services.tool_adapters import PHREEQCAdapter
            is_sweep = "pH_min" in simulation_inputs or "pH_max" in simulation_inputs
            phreeqc_tool_id = "phreeqc.aqueous_sweep.v1" if is_sweep else "phreeqc.aqueous_equilibrium.v1"
            try:
                checked = PHREEQCAdapter(sweep=is_sweep).validate_inputs(simulation_inputs)
                from app.services.simulation.phreeqc import ELEMENT_TOTALS
                unsupported = sorted(set(checked["totals_molal"]) - ELEMENT_TOTALS)
                if unsupported:
                    raise ValueError(f"지원하지 않는 원소 총량: {', '.join(unsupported)}")
            except (TypeError, ValueError) as exc:
                action = "ABSTAIN"
                missing = [str(exc)]
                reasons = ["입력이 현재 PHREEQC adapter의 검증 계약을 통과하지 못했습니다."]
            else:
                selected_id = phreeqc_tool_id
                from app.services.simulation.cache import phreeqc_cache_identity
                from app.services.tool_registry import ToolRegistry
                definition=ToolRegistry().get(phreeqc_tool_id)
                expected_key,_=phreeqc_cache_identity(tool_id=phreeqc_tool_id,tool_version=definition.version,
                    topic_id=int(record["topic_id"]),experiment_id=int(record["id"]),process_step_id=process_step_id,parameters=checked)
                cached=next((run for run in (simulation_runs or []) if run.get("idempotency_key")==expected_key and run.get("status")=="completed"),None)
                if cached:
                    action="REVIEW_RESULT"
                    existing_result_id=cached["id"]
                    reasons=["동일한 Topic·실험·단계·입력·도구·데이터베이스의 완료 계산이 있습니다. 새 실행 대신 기존 결과와 계보를 검토하도록 연결합니다."]
                else:
                    nodes = [
                        {"key": "validate_record", "tool_id": "experiment.data_quality.v1", "depends_on": [], "inputs": {}},
                        {"key": "phreeqc_simulation", "tool_id": phreeqc_tool_id, "depends_on": ["validate_record"],
                         "inputs": {"inputs": checked, "process_step_id": process_step_id}},
                    ]
                    if approval_confirmed:
                        action = "RUN_SIMULATION"
                        executable = True
                        reasons = ["사용자가 입력한 분석 총량·온도·pH를 PHREEQC Worker DAG로 전달합니다."]
                    else:
                        action = "REQUIRES_REVIEW"
                        executable = False
                        reasons = ["입력값과 데이터베이스 적합성을 검토하고 명시적으로 승인하면 실행할 수 있습니다."]
    elif any(term in goal_text for term in ("openfoam", "cfd", "유동", "유체", "혼합 유동")):
        action = "ABSTAIN"
        reasons = ["현재 선택된 목표에 실행 가능한 승인된 CFD 계획이 없습니다. 지원 기하학·격자·물성·VM 상태와 별도 승인이 필요합니다."]
        missing = ["지원 형상의 검토된 CFD 케이스", "사용자 명시 실행 승인"]
    elif action == "REVIEW_RESULT" or action == "GENERATE_EXPLANATION":
        executable = False
    elif action == "REQUEST_DATA":
        missing = list(selected.get("missing_inputs", [])) if selected else ["연구 목표에 맞는 입력 자료"]
    else:
        action = "ABSTAIN"
        reasons = ["요청을 기존 allowlist 도구와 안전하게 연결할 수 없어 실행 계획을 만들지 않았습니다."]

    if action != "GENERATE_EXPLANATION" and selected and selected.get("readiness") in {"UNSUPPORTED", "UNAVAILABLE"}:
        action = "ABSTAIN"
        executable = False
        nodes = []
        reasons = [selected.get("reason", "지원되지 않는 도구 또는 입력입니다.")]

    return {
        "action": action,
        "topic_id": record.get("topic_id"),
        "experiment_id": record.get("id"),
        "goal": goal,
        "nodes": nodes,
        "dependencies": [{"node": node["key"], "depends_on": node["depends_on"]} for node in nodes],
        "selected_tool_id": selected_id if action in {"RUN_ANALYSIS", "RUN_SIMULATION", "RUN_DATA_VALIDATION", "REQUIRES_REVIEW"} else None,
        "reasons": [reason for reason in reasons if reason],
        "missing_inputs": missing,
        "estimated_resources": {"execution_mode": "local durable Worker" if executable else "not scheduled",
                                 "timeout_seconds": 300 if executable else None,
                                 "memory_estimate": None},
        "approval_required": approval_required,
        "approval_confirmed": approval_confirmed,
        "existing_result_id": existing_result_id,
        "executable": executable,
        "decision_policy": "RuleBasedDecisionPolicy",
        "scientific_state": state,
        "notice": "계획 생성은 실행 승인이 아닙니다. 수치·시료·출처를 추정하지 않으며 미지원 요청은 보류합니다.",
    }
