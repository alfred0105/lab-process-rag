"""Deterministic simulation and calculation API routes."""

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, selectinload

from app.db.database import get_db
from app.db.models import Experiment, SimulationRun
from app.schemas.core import (
    AqueousEquilibriumRequest,
    AqueousSweepRequest,
    OpenFOAMRunRequest,
    PHEstimateRequest,
    StirredReactionPathRequest,
)
from app.api.experiment_serialization import (
    experiment_query as exp_query,
    serialize_experiment as serialize_exp,
)
from app.services.calculator.service import dilution, ratio
from app.services.material_analysis.service import sha256 as sha256_bytes
from app.services.material_sources import MaterialLookupUnavailable, lookup_material
from app.services.simulation.coating_prefill import (
    apply_gemma_coating_map,
    make_gemma_mapping_record,
)
from app.services.simulation.film_postprocess import (
    solvent_catalog,
    simulate_film_drying,
    simulate_thermal_cycle,
)
from app.services.simulation.hydrothermal import (
    calculate_hydrothermal_water_state,
    zno_literature_growth_reference,
)
from app.services.simulation.magnetic_stirring import characterize_magnetic_stirring
from app.services.simulation.openfoam import plan_simple_rushton_case
from app.services.simulation.status import simulation_runtime_status
from app.services.simulation.ph import estimate_solution_ph, SYSTEMS as PH_SYSTEMS
from app.services.simulation.phreeqc import (
    calculate_aqueous_equilibrium,
    sweep_aqueous_equilibrium,
    simulate_stirred_reaction_path,
)
from app.services.simulation.readiness import assess_simulation_inputs
from app.services.simulation.spin_coating import estimate_spin_coated_film
from app.services.llm import (
    AISettings,
    LLMUnavailable,
    configured_provider,
    inference_semaphore,
)

router = APIRouter()


@router.get("/simulations/ph/species")
def ph_species():
    return {"species": sorted(PH_SYSTEMS), "model_id": "ideal_dilute_acid_base_v1"}


@router.get("/materials/lookup")
def material_lookup(q: str = Query(min_length=2, max_length=120)):
    try:
        return lookup_material(q)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except MaterialLookupUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/simulations/status")
def simulation_status():
    return simulation_runtime_status()


@router.get("/experiments/{experiment_id}/simulation-inputs")
def experiment_simulation_inputs(experiment_id: int, db: Session = Depends(get_db)):
    experiment = exp_query(db).filter_by(id=experiment_id).first()
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.demo:
        raise HTTPException(422, "Simulation input review uses non-demo records only")
    return assess_simulation_inputs(serialize_exp(experiment))


@router.get("/experiments/{experiment_id}/simulations/openfoam-plan")
def experiment_openfoam_plan(experiment_id: int, db: Session = Depends(get_db)):
    experiment = exp_query(db).filter_by(id=experiment_id).first()
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.demo:
        raise HTTPException(422, "OpenFOAM planning uses non-demo records only")
    return plan_simple_rushton_case(serialize_exp(experiment))


def _simulation_run_payload(item: SimulationRun):
    return {
        "id": item.id,
        "experiment_id": item.experiment_id,
        "process_step_id": item.process_step_id,
        "model_id": item.model_id,
        "status": item.status,
        "inputs": item.input_json,
        "results": item.result_json,
        "log": item.log_text[-12000:],
        "error": item.error_text,
        "created_at": item.created_at.isoformat() + "Z",
        "started_at": item.started_at.isoformat() + "Z" if item.started_at else None,
        "finished_at": item.finished_at.isoformat() + "Z" if item.finished_at else None,
    }


@router.post("/experiments/{experiment_id}/simulations/openfoam-runs", status_code=202)
def start_openfoam_run(
    experiment_id: int, payload: OpenFOAMRunRequest, db: Session = Depends(get_db)
):
    experiment = exp_query(db).filter_by(id=experiment_id).first()
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.demo:
        raise HTTPException(422, "CFD execution is disabled for demo records")
    if not payload.approval_confirmed:
        raise HTTPException(
            409,
            {
                "reason": "explicit_openfoam_approval_required",
                "requires_human_approval": True,
            },
        )
    record = serialize_exp(experiment)
    plan = plan_simple_rushton_case(record)
    if plan["status"] != "ready_for_review":
        raise HTTPException(
            422,
            {
                "message": "OpenFOAM case inputs are incomplete or incompatible; no simulation was started.",
                "plan": plan,
            },
        )
    state = simulation_status()
    if not state["openfoam_installed"] or not state["openfoam_template_available"]:
        raise HTTPException(
            503, "The local OpenFOAM 14 simpleRushtonMRF template is not available."
        )
    checks = {item["key"]: item.get("value_si") for item in plan["checks"]}
    config = {
        "tank_diameter_m": checks["cylindrical_tank_diameter"],
        "tank_height_m": checks["cylindrical_tank_height"],
        "impeller_diameter_m": checks["impeller_diameter"],
        "blade_count": checks["blade_count"],
        "rpm": checks["stirring_speed"],
        "nu_m2_s": checks["kinematic_viscosity"],
    }
    stable = {
        "tool_id": "openfoam.simpleRushtonMRF.v1",
        "tool_version": "14",
        "template": "simpleRushtonMRF",
        "experiment_id": experiment.id,
        "inputs": config,
    }
    idempotency_key = sha256_bytes(
        json.dumps(
            stable, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    )
    existing = (
        db.query(SimulationRun).filter_by(idempotency_key=idempotency_key).first()
    )
    if existing and existing.status in {"queued", "running", "completed"}:
        return _simulation_run_payload(existing)
    if existing and not payload.retry_failed:
        raise HTTPException(
            409,
            {
                "reason": "failed_openfoam_run_requires_explicit_retry",
                "simulation_run_id": existing.id,
                "status": existing.status,
            },
        )
    target_step = next(
        (
            step
            for step in experiment.steps
            if any(
                "stir" in value.name.lower() or "교반" in value.name
                for value in step.variables
            )
        ),
        None,
    )
    job_data = {
        **config,
        "template": "OpenFOAM 14 simpleRushtonMRF",
        "source_record_code": experiment.code,
        "measured_data_modified": False,
        "explicit_approval": True,
        "approved_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
        + "Z",
        "idempotency_payload": stable,
        "attempt": (existing.attempt + 1 if existing else 1),
    }
    if existing:
        if existing.attempt >= existing.max_attempts:
            raise HTTPException(
                409,
                {
                    "reason": "maximum_openfoam_attempts_reached",
                    "max_attempts": existing.max_attempts,
                },
            )
        retry_history = list((existing.input_json or {}).get("retry_history", []))
        retry_history.append(
            {
                "status": existing.status,
                "error_code": existing.error_code,
                "error": existing.error_text,
                "finished_at": existing.finished_at.isoformat() + "Z"
                if existing.finished_at
                else None,
            }
        )
        job_data["retry_history"] = retry_history
        existing.status = "queued"
        existing.input_json = job_data
        existing.result_json = None
        existing.error_text = ""
        existing.error_code = ""
        existing.cancel_requested = False
        existing.worker_id = None
        existing.lease_expires_at = None
        existing.finished_at = None
        existing.attempt += 1
        existing.started_at = None
        existing.log_text = "Explicit retry queued after prior failure."
        item = existing
    else:
        item = SimulationRun(
            experiment_id=experiment.id,
            process_step_id=target_step.id if target_step else None,
            model_id=plan["model_id"],
            status="queued",
            idempotency_key=idempotency_key,
            input_json=job_data,
            timeout_seconds=1800,
            attempt=0,
            max_attempts=2,
            log_text="Inputs passed geometry checks and explicit VM execution approval.",
        )
        db.add(item)
    try:
        db.commit()
        db.refresh(item)
    except Exception as exc:
        db.rollback()
        claimed = (
            db.query(SimulationRun).filter_by(idempotency_key=idempotency_key).first()
        )
        if claimed:
            raise HTTPException(
                409,
                {
                    "reason": "duplicate_openfoam_job_claimed",
                    "simulation_run_id": claimed.id,
                    "status": claimed.status,
                },
            ) from exc
        raise
    return _simulation_run_payload(item)


@router.get("/experiments/{experiment_id}/simulations/openfoam-runs")
def list_openfoam_runs(experiment_id: int, db: Session = Depends(get_db)):
    experiment = db.get(Experiment, experiment_id)
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.demo:
        raise HTTPException(
            422, "OpenFOAM simulation history is disabled for demo records"
        )
    return [
        _simulation_run_payload(item)
        for item in db.query(SimulationRun)
        .filter_by(experiment_id=experiment_id)
        .order_by(SimulationRun.created_at.desc())
        .limit(30)
        .all()
    ]


@router.get("/simulations/openfoam-runs/{run_id}")
def get_openfoam_run(
    run_id: int, topic_id: int = Query(..., gt=0), db: Session = Depends(get_db)
):
    item = (
        db.query(SimulationRun)
        .join(Experiment, SimulationRun.experiment_id == Experiment.id)
        .filter(SimulationRun.id == run_id, Experiment.topic_id == topic_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Simulation run not found")
    return _simulation_run_payload(item)


@router.post("/simulations/ph/estimate")
def estimate_ph(payload: PHEstimateRequest):
    try:
        return estimate_solution_ph(
            payload.water_volume_ml, [item.model_dump() for item in payload.reagents]
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc))


@router.post("/simulations/aqueous-equilibrium")
def aqueous_equilibrium(payload: AqueousEquilibriumRequest):
    try:
        return calculate_aqueous_equilibrium(**payload.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(422, f"PHREEQC calculation failed: {exc}")


@router.post("/simulations/aqueous-equilibrium/sweep")
def aqueous_equilibrium_sweep(payload: AqueousSweepRequest):
    values = payload.model_dump()
    try:
        return sweep_aqueous_equilibrium(**values)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(422, f"PHREEQC sweep failed: {exc}")


@router.post("/simulations/stirred-reaction-path")
def stirred_reaction_path(payload: StirredReactionPathRequest):
    values = payload.model_dump()
    values.pop("phases", None)
    try:
        return simulate_stirred_reaction_path(**values)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(422, f"PHREEQC reaction-path calculation failed: {exc}")


@router.post("/simulations/magnetic-stir-bar")
def magnetic_stir_bar(payload: dict):
    try:
        return characterize_magnetic_stirring(**payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/simulations/hydrothermal/water-state")
def hydrothermal_water_state(payload: dict):
    try:
        return calculate_hydrothermal_water_state(**payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/simulations/hydrothermal/literature-growth-reference")
def hydrothermal_growth_reference(payload: dict):
    try:
        return zno_literature_growth_reference(**payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/simulations/coating/spin")
def spin_coating_estimate(payload: dict, db: Session = Depends(get_db)):
    try:
        source_id = payload.get("source_experiment_id")
        if source_id is not None:
            source = (
                db.query(Experiment)
                .options(
                    selectinload(Experiment.materials), selectinload(Experiment.results)
                )
                .filter_by(id=int(source_id))
                .first()
            )
            if (
                source is None
                or source.demo
                or source.status in {"planned", "reference"}
            ):
                raise ValueError(
                    "코팅액 출처는 데모·문헌 참고·계획 기록이 아닌 실제 실험 기록이어야 합니다."
                )
            payload = {
                **payload,
                "coating_material": f"{source.name} · {', '.join(m.name for m in source.materials)}",
                "source_experiment_id": source.id,
            }
        return estimate_spin_coated_film(**payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/simulations/coating/runs", status_code=201)
def save_coating_simulation_run(payload: dict, db: Session = Depends(get_db)):
    """화면 미리보기는 저장하지 않고, 서버 재계산 결과를 실제 실험에 연결한다."""
    try:
        experiment_id = int(payload["experiment_id"])
        experiment = exp_query(db).filter_by(id=experiment_id).first()
        if not experiment:
            raise HTTPException(404, "Experiment not found")
        if experiment.demo or experiment.status in {"planned", "reference"}:
            raise HTTPException(422, "Coating simulation history requires a real experiment record")

        submitted = payload.get("inputs")
        if not isinstance(submitted, dict):
            raise HTTPException(400, "Simulation inputs are required")
        requested_steps = submitted.get("process_step_ids") or {}
        valid_step_ids = {step.id for step in experiment.steps}
        stage_step_ids = {}
        if not isinstance(requested_steps, dict) or set(requested_steps) - {"spin", "drying", "thermal"}:
            raise HTTPException(400, "Process-step links must use spin, drying, or thermal keys")
        for stage_name, step_id in requested_steps.items():
            if step_id is None:
                continue
            try:
                parsed_step_id = int(step_id)
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, "Process-step link must be an integer") from exc
            if parsed_step_id not in valid_step_ids:
                raise HTTPException(422, "Process-step link must belong to the selected experiment")
            stage_step_ids[stage_name] = parsed_step_id
        spin = submitted.get("spin")
        if not isinstance(spin, dict):
            raise HTTPException(400, "Spin-coating inputs are required")
        spin = {
            **spin,
            "source_experiment_id": experiment.id,
            "coating_material": f"{experiment.name} · {', '.join(item.name for item in experiment.materials)}",
        }
        spin_result = estimate_spin_coated_film(**spin)
        stages = [{"tool_id": "coating.spin.ebp.v1", "status": "COMPLETED",
                   "process_step_id": stage_step_ids.get("spin"), "result": spin_result}]

        drying = submitted.get("drying")
        if drying:
            if not isinstance(drying, dict):
                raise HTTPException(400, "Drying inputs must be an object")
            drying_result = simulate_film_drying(
                **{**drying, "wet_thickness_um": spin_result["results"]["end_of_spin_wet_thickness_um"]}
            )
            stages.append({"tool_id": "coating.drying.solvent.v1", "status": "COMPLETED",
                           "process_step_id": stage_step_ids.get("drying"), "result": drying_result})

        thermal = submitted.get("thermal")
        if thermal:
            if not isinstance(thermal, dict):
                raise HTTPException(400, "Thermal-cycle inputs must be an object")
            thermal_result = simulate_thermal_cycle(**thermal)
            stages.append({"tool_id": "coating.thermal.profile.v1", "status": "COMPLETED",
                           "process_step_id": stage_step_ids.get("thermal"), "result": thermal_result})

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        run = SimulationRun(
            experiment_id=experiment.id,
            process_step_id=stage_step_ids.get("spin"),
            model_id="coating.process-chain.v1",
            status="completed",
            input_json={"workflow": "spin_to_dry_to_thermal", "inputs": submitted, "source_experiment_id": experiment.id},
            result_json={
                "source_type": "SIMULATION",
                "stages": stages,
                "input_property_estimate": submitted.get("property_estimate"),
                "input_chemistry_estimate": submitted.get("chemistry_estimate"),
            },
            started_at=now,
            finished_at=now,
            log_text="Deterministic coating models re-executed and saved for topic-level integrated analysis.",
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        return _simulation_run_payload(run)
    except HTTPException:
        db.rollback()
        raise
    except (TypeError, ValueError, KeyError) as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc


@router.post("/simulations/coating/prefill")
def coating_simulation_prefill(payload: dict, db: Session = Depends(get_db)):
    try:
        experiment_id = int(payload["experiment_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(400, "실험 기록 ID가 필요합니다.") from exc
    coating_cycles = payload.get("coating_cycles")
    if coating_cycles is not None and (
        isinstance(coating_cycles, bool) or not isinstance(coating_cycles, int)
        or not 1 <= coating_cycles <= 30
    ):
        raise HTTPException(400, "코팅 횟수는 1~30회 정수로 입력해야 합니다.")
    experiment = exp_query(db).filter_by(id=experiment_id).first()
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.demo or experiment.status in {"planned", "reference"}:
        raise HTTPException(
            422, "Gemma 코팅 입력 연결은 실제 실험 기록에서만 사용할 수 있습니다."
        )
    settings = AISettings.from_environment()
    try:
        provider = configured_provider(settings)
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from exc
    if provider is None:
        raise HTTPException(
            503,
            "Local Gemma is disabled. Enable the local model to map coating inputs.",
        )
    record = serialize_exp(experiment)
    semaphore = inference_semaphore()
    if not semaphore.acquire(timeout=2.0):
        raise HTTPException(
            503, "Gemma is busy. Retry shortly.", headers={"Retry-After": "2"}
        )
    try:
        mapped = provider.map_coating_inputs(make_gemma_mapping_record(record))
    except LLMUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    finally:
        semaphore.release()
    response = apply_gemma_coating_map(record, mapped, coating_cycles)
    response.update(
        {
            "experiment_id": experiment.id,
            "record_code": experiment.code,
            "model": settings.ollama_model,
            "record_was_modified": False,
            "simulation_was_run": False,
        }
    )
    return response


@router.get("/simulations/coating/solvents")
def coating_solvent_catalog():
    return {
        "model_id": "SolVap-LPMSEM-mixed-solvent-film-drying-adapter-v1",
        "solvents": solvent_catalog(),
    }


@router.post("/simulations/coating/drying")
def coating_drying(payload: dict):
    try:
        return simulate_film_drying(**payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/simulations/coating/thermal-cycle")
def coating_thermal_cycle(payload: dict):
    try:
        return simulate_thermal_cycle(**payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@router.post("/calculate/dilution")
def calc_dilution(p: dict):
    try:
        return dilution(
            float(p["c1"]),
            float(p["v1"]),
            float(p["c2"]) if p.get("c2") is not None else None,
            float(p["v2"]) if p.get("v2") is not None else None,
        )
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))


@router.post("/calculate/molar-ratio")
def calc_ratio(p: dict):
    try:
        return ratio(float(p["a"]), float(p["b"]), p.get("basis", "molar"))
    except (KeyError, ValueError) as e:
        raise HTTPException(400, str(e))
