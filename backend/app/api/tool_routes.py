"""Tool readiness, recommendations, and allowlisted execution routes."""

import math
import os
import plistlib
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.analysis_routes import serialize_analysis
from app.api.experiment_serialization import (
    experiment_query as exp_query,
    serialize_experiment as serialize_exp,
)
from app.db.models import MaterialAnalysisRun, SimulationRun
from app.db.database import get_db
from app.schemas.core import ToolExecutionRequest
from app.services.scientific_data import make_observation
from app.services.simulation.cache import phreeqc_cache_identity
from app.services.simulation.status import simulation_runtime_status
from app.services.tool_adapters import PHREEQCAdapter
from app.services.tool_registry import (
    ResultValidator,
    ToolRegistry,
    ValidationGate,
    recommend_tools,
)

# 도구 선택은 실행 권한이 아니다. 여기서는 allowlist, 입력 검증, 승인 gate를 그대로 적용한다.
router = APIRouter()


@router.get("/analysis/tools")
def analysis_tools():
    specialist_python = Path(
        os.environ.get(
            "LAB_PROCESS_RAG_SPECIALIST_PYTHON",
            str(
                Path.home()
                / ".local/share/lab-process-rag/specialist-python/bin/python"
            ),
        )
    )
    specialist_versions = {}
    if specialist_python.exists():
        try:
            output = subprocess.check_output(
                [
                    str(specialist_python),
                    "-c",
                    "import importlib.metadata as m; print(';'.join(f'{n}={m.version(n)}' for n in ['hyperspy','exspy','py4DSTEM','LiberTEM']))",
                ],
                text=True,
                timeout=5,
            )
            specialist_versions = dict(
                part.split("=", 1) for part in output.strip().split(";") if "=" in part
            )
        except (OSError, subprocess.SubprocessError):
            pass

    # 설치 여부만으로 버전을 추정하지 않는다. 앱 번들의 선언값이나
    # 실행 파일이 직접 보고한 버전만 UI에 표시하고, 확인 불가하면 비워 둔다.
    gsas_app = next(Path.home().glob("g2main*/GSAS-II/GSAS-II.app"), None)
    gwyddion_binary = shutil.which("gwyddion")
    ilastik_app = next(
        (path for path in (Path.home() / "Applications").glob("ilastik*.app")), None
    )
    bundle_versions = {}
    for tool_id, app in (("gsas_ii", gsas_app), ("ilastik", ilastik_app)):
        if app is None:
            bundle_versions[tool_id] = None
            continue
        try:
            with (app / "Contents/Info.plist").open("rb") as manifest:
                metadata = plistlib.load(manifest)
            bundle_versions[tool_id] = metadata.get(
                "CFBundleShortVersionString"
            ) or metadata.get("CFBundleVersion")
        except (OSError, plistlib.InvalidFileException, ValueError):
            bundle_versions[tool_id] = None

    gwyddion_version = None
    if gwyddion_binary:
        try:
            gwyddion_version = (
                subprocess.check_output(
                    [gwyddion_binary, "--version"],
                    text=True,
                    stderr=subprocess.STDOUT,
                    timeout=5,
                ).strip()[:120]
                or None
            )
        except (OSError, subprocess.SubprocessError):
            pass

    installed = {
        "gsas_ii": {
            "installed": bool(gsas_app),
            "version": bundle_versions["gsas_ii"],
        },
        "gwyddion": {
            "installed": bool(gwyddion_binary),
            "version": gwyddion_version,
        },
        "hyperspy_exspy": {
            "installed": all(
                name in specialist_versions for name in ("hyperspy", "exspy")
            ),
            "version": "/".join(
                specialist_versions.get(name, "") for name in ("hyperspy", "exspy")
            ).strip("/")
            or None,
        },
        "py4dstem_libertem": {
            "installed": all(
                name in specialist_versions for name in ("py4DSTEM", "LiberTEM")
            ),
            "version": "/".join(
                specialist_versions.get(name, "") for name in ("py4DSTEM", "LiberTEM")
            ).strip("/")
            or None,
        },
        "ilastik": {
            "installed": bool(ilastik_app),
            "version": bundle_versions["ilastik"],
        },
    }

    def specialist(tool_id, modality, purpose, required_data, url):
        availability = installed[tool_id]
        return {
            "tool_id": tool_id,
            "modality": modality,
            "purpose": purpose,
            "required_data": required_data,
            "installed": availability["installed"],
            "version": availability["version"],
            "status": "installed_adapter_needed"
            if availability["installed"]
            else "not_installed_adapter_needed",
            "url": url,
        }

    return {
        "pilot_tools": [
            {
                "tool_id": "xrd.local_peaks.v1",
                "name": "XRD peak preview",
                "modality": "xrd",
                "method": "deterministic signal processing",
                "status": "ready",
                "limits": "Reports observed local maxima only; does not identify phases or perform Rietveld refinement.",
            },
            {
                "tool_id": "afm.plane_level_roughness.v1",
                "name": "AFM surface roughness",
                "modality": "afm",
                "method": "plane leveling and deterministic metrics",
                "status": "ready",
                "limits": "Requires a calibrated rectangular height grid; review scan-line artifacts and leveling assumptions.",
            },
            {
                "tool_id": "microscopy.otsu_components.v1",
                "name": "SEM/TEM threshold preview",
                "modality": "sem|tem",
                "method": "Otsu threshold plus connected components",
                "status": "ready",
                "limits": "Exploratory classical image processing, not a trained scientific segmentation model; requires scale calibration and human review.",
            },
        ],
        "specialist_adapters": [
            specialist(
                "gsas_ii",
                "xrd",
                "Phase identification and crystal-structure refinement from diffraction patterns",
                "Calibrated powder/single-crystal diffraction exports with instrument metadata and candidate structure models",
                "https://gsas-ii.readthedocs.io/en/latest/",
            ),
            specialist(
                "gwyddion",
                "afm",
                "SPM leveling, roughness, grain and profile analysis",
                "AFM height-map export with calibrated lateral and vertical axes",
                "https://gwyddion.net/documentation/user-guide-en/",
            ),
            specialist(
                "hyperspy_exspy",
                "eds_eels",
                "EDS/EELS spectrum and spectrum-image analysis",
                "Instrument spectrum or spectrum-image file; not a regular SEM/TEM photo",
                "https://hyperspy.org/exspy/",
            ),
            specialist(
                "py4dstem_libertem",
                "4dstem",
                "4D-STEM diffraction, orientation and detector-data processing",
                "Calibrated 4D-STEM scan with a diffraction pattern at each probe position",
                "https://py4dstem.readthedocs.io/en/stable/",
            ),
            specialist(
                "ilastik",
                "sem|tem",
                "Interactive pixel segmentation and object classification using researcher labels",
                "SEM/TEM image plus user-labeled examples for the classes of interest",
                "https://www.ilastik.org/documentation/pixelclassification/pixelclassification",
            ),
        ],
        "policy": "Analysis outputs are observations with provenance, not causal scientific claims. Human review is required before using them as accepted experiment results.",
    }


@router.get("/tools/registry")
def tool_registry():
    return {
        "tools": ToolRegistry().list(),
        "selection_policy": "rule_based_readiness_v1",
        "learned_jev_head_available": False,
        "runtime_and_memory": "Not measured for each tool; null values mean unknown.",
    }


@router.get("/experiments/{experiment_id}/tools/recommend")
def recommend_experiment_tools(
    experiment_id: int,
    goal: str = Query("", max_length=500),
    db: Session = Depends(get_db),
):
    experiment = exp_query(db).filter_by(id=experiment_id).first()
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    runs = [
        serialize_analysis(item)
        for item in db.query(MaterialAnalysisRun)
        .filter_by(experiment_id=experiment_id)
        .all()
    ]
    status = simulation_runtime_status()
    return recommend_tools(
        serialize_exp(experiment),
        runs,
        goal=goal,
        openfoam_installed=status["openfoam_installed"],
        openfoam_template_available=status["openfoam_template_available"],
    )


@router.post("/tools/execute")
def execute_scientific_tool(
    payload: ToolExecutionRequest, db: Session = Depends(get_db)
):
    """Execute only explicitly supported deterministic adapters and persist provenance."""
    experiment = exp_query(db).filter_by(id=payload.experiment_id).first()
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if payload.process_step_id is not None and not any(
        step.id == payload.process_step_id for step in experiment.steps
    ):
        raise HTTPException(
            422, "Selected process step does not belong to this experiment"
        )
    tool = ToolRegistry().get(payload.tool_id)
    if not tool:
        raise HTTPException(404, "Unknown scientific tool")
    if payload.tool_id.startswith("openfoam."):
        raise HTTPException(
            409,
            "OpenFOAM requires the separate geometry review and explicit VM approval workflow",
        )
    if payload.tool_id.startswith(("xrd.", "afm.", "microscopy.")):
        run = (
            db.get(MaterialAnalysisRun, payload.analysis_run_id)
            if payload.analysis_run_id
            else None
        )
        if not run or run.experiment_id != experiment.id:
            raise HTTPException(422, "Select an analysis run linked to this experiment")
        if run.tool_id != payload.tool_id:
            raise HTTPException(
                422, "Selected tool does not match the saved analysis run"
            )
        if run.analysis_status != "completed":
            raise HTTPException(
                409,
                "Analysis is not complete; upload the original measurement through the analysis workflow",
            )
        checked = ResultValidator.validate(tool, run.result_json or {})
        if not checked["valid"]:
            raise HTTPException(
                422, {"reason": "saved_analysis_output_invalid", "validation": checked}
            )
        return {
            "status": "ALREADY_ANALYZED",
            "tool_id": tool.tool_id,
            "analysis_run": serialize_analysis(run),
            "validation": checked,
            "provenance": {
                "original_sha256": run.sha256,
                "algorithm_version": (run.result_json or {}).get(
                    "algorithm_version", "unknown"
                ),
                "persisted": True,
            },
        }
    if payload.tool_id == "experiment.data_quality.v1":
        gate = ValidationGate.validate(
            {"readiness": "READY", "execution_policy": "read_only"}
        )
        if not gate["allowed"]:
            raise HTTPException(409, gate["reason"])
        record = serialize_exp(experiment)
        issues = []
        for step in record["steps"]:
            for variable in step["variables"]:
                if not str(variable.get("value", "")).strip():
                    issues.append(
                        {
                            "step": step["name"],
                            "field": variable["name"],
                            "issue": "missing_value",
                        }
                    )
                if variable.get("value") and not variable.get("unit"):
                    issues.append(
                        {
                            "step": step["name"],
                            "field": variable["name"],
                            "issue": "missing_unit",
                        }
                    )
        return {
            "status": "completed",
            "tool_id": tool.tool_id,
            "result": {
                "issue_count": len(issues),
                "issues": issues,
                "checked_conditions": sum(
                    len(step["variables"]) for step in record["steps"]
                ),
            },
            "source": "saved_experiment_record",
        }
    if payload.tool_id not in {
        "phreeqc.aqueous_equilibrium.v1",
        "phreeqc.aqueous_sweep.v1",
    }:
        raise HTTPException(501, "This registered tool has no executable adapter yet")
    adapter = PHREEQCAdapter(sweep=payload.tool_id == "phreeqc.aqueous_sweep.v1")
    try:
        parameters = adapter.validate_inputs(payload.inputs)
    except Exception as exc:
        raise HTTPException(422, f"Tool input validation failed: {exc}") from exc
    if any(
        not math.isfinite(float(value))
        for value in parameters.get("totals_molal", {}).values()
    ):
        raise HTTPException(422, "Concentration inputs must be finite numbers")
    gate = ValidationGate.validate(
        {
            "readiness": "REQUIRES_REVIEW",
            "execution_policy": "review_inputs_before_run",
        },
        approval_granted=payload.approval_confirmed,
    )
    if not gate["allowed"]:
        raise HTTPException(
            409, {"reason": "scientific_input_review_required", "validation_gate": gate}
        )
    model_id = "PHREEQC-3 / phreeqc.dat"
    idempotency_key, stable_input = phreeqc_cache_identity(
        tool_id=tool.tool_id,
        tool_version=tool.version,
        topic_id=experiment.topic_id,
        experiment_id=experiment.id,
        process_step_id=payload.process_step_id,
        parameters=parameters,
    )
    existing = (
        db.query(SimulationRun).filter_by(idempotency_key=idempotency_key).first()
    )
    if existing and existing.status == "completed":
        return {
            "status": "REUSED",
            "tool_id": tool.tool_id,
            "simulation_run_id": existing.id,
            "result": existing.result_json,
            "provenance": {
                "input": parameters,
                "model_id": model_id,
                "idempotency_key": idempotency_key,
            },
        }
    if existing and existing.status in {"queued", "running"}:
        raise HTTPException(
            409,
            {
                "reason": "identical_execution_already_running",
                "simulation_run_id": existing.id,
                "status": existing.status,
            },
        )
    if (
        existing
        and existing.status
        in {"failed", "invalid_output", "timed_out", "cancelled", "requires_review"}
        and not payload.retry_failed
    ):
        raise HTTPException(
            409,
            {
                "reason": "previous_attempt_failed_retry_must_be_explicit",
                "simulation_run_id": existing.id,
                "status": existing.status,
            },
        )
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    if existing:
        attempts = (
            int(existing.attempt or (existing.input_json or {}).get("attempt", 1)) + 1
        )
        if attempts > existing.max_attempts:
            raise HTTPException(
                409,
                {
                    "reason": "maximum_explicit_retries_reached",
                    "simulation_run_id": existing.id,
                    "max_attempts": existing.max_attempts,
                },
            )
        history = list((existing.input_json or {}).get("retry_history", []))
        history.append(
            {
                "status": existing.status,
                "error": existing.error_text,
                "finished_at": existing.finished_at.isoformat() + "Z"
                if existing.finished_at
                else None,
            }
        )
        existing.status = "running"
        existing.input_json = {
            **parameters,
            "attempt": attempts,
            "retry_history": history,
            "idempotency_payload": stable_input,
        }
        existing.attempt = attempts
        existing.worker_id = f"request-{uuid.uuid4().hex}"
        existing.heartbeat_at = started
        existing.lease_expires_at = started + timedelta(minutes=5)
        existing.timeout_seconds = 300
        existing.cancel_requested = False
        existing.result_json = None
        existing.error_text = ""
        existing.error_code = ""
        existing.started_at = started
        existing.finished_at = None
        existing.log_text = "Explicit retry started after a prior failed attempt."
        run = existing
    else:
        run = SimulationRun(
            experiment_id=experiment.id,
            process_step_id=payload.process_step_id,
            model_id=tool.tool_id,
            status="running",
            idempotency_key=idempotency_key,
            input_json={
                **parameters,
                "attempt": 1,
                "idempotency_payload": stable_input,
            },
            started_at=started,
            worker_id=f"request-{uuid.uuid4().hex}",
            heartbeat_at=started,
            lease_expires_at=started + timedelta(minutes=5),
            timeout_seconds=300,
            attempt=1,
            max_attempts=3,
            log_text="Inputs passed Pydantic validation and the explicit review gate.",
        )
        db.add(run)
    try:
        db.commit()
        db.refresh(run)
    except Exception as exc:
        db.rollback()
        conflict = (
            db.query(SimulationRun).filter_by(idempotency_key=idempotency_key).first()
        )
        if conflict:
            raise HTTPException(
                409,
                {
                    "reason": "duplicate_execution_claimed_concurrently",
                    "simulation_run_id": conflict.id,
                    "status": conflict.status,
                },
            ) from exc
        raise
    try:
        result = adapter.execute(parameters)
    except Exception as exc:
        run.status = "failed"
        run.worker_id = None
        run.lease_expires_at = None
        run.error_code = "PHREEQC_EXECUTION_FAILED"
        run.log_text = "PHREEQC adapter failed before producing a result."
        run.error_text = str(exc)[:4000]
        run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        if isinstance(exc, RuntimeError):
            raise HTTPException(503, str(exc))
        if isinstance(exc, ValueError):
            raise HTTPException(422, str(exc))
        raise HTTPException(422, f"Scientific tool failed: {exc}")
    validation = adapter.validate_outputs(result)
    if not validation["valid"]:
        run.status = "invalid_output"
        run.worker_id = None
        run.lease_expires_at = None
        run.error_code = "OUTPUT_VALIDATION_FAILED"
        run.result_json = result
        run.log_text = (
            "PHREEQC returned output that failed scientific schema validation."
        )
        run.error_text = str(validation)
        run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        raise HTTPException(
            422,
            {"reason": "scientific_output_validation_failed", "validation": validation},
        )

    def persist_phreeqc_result(raw_result):
        finished = datetime.now(timezone.utc).replace(tzinfo=None)
        result = {
            **raw_result,
            "provenance": {
                "tool_id": tool.tool_id,
                "tool_version": tool.version,
                "model_id": model_id,
                "database_id": "phreeqc.dat",
                "input": parameters,
                "assumptions": raw_result.get("limitations", []),
                "validation": validation,
                "idempotency_key": idempotency_key,
                "review_status": "COMPUTED",
                "source_type": "SIMULATION",
                "parent_data_ids": [f"experiment:{experiment.id}"]
                + (
                    [f"process-step:{payload.process_step_id}"]
                    if payload.process_step_id
                    else []
                ),
                "started_at": started.isoformat() + "Z",
                "finished_at": finished.isoformat() + "Z",
            },
        }
        run.status = "completed"
        run.worker_id = None
        run.lease_expires_at = None
        run.result_json = result
        run.log_text = "PHREEQC adapter completed and passed output validation."
        run.finished_at = finished
        db.flush()
        for key, value in raw_result.items():
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(float(value))
            ):
                db.add(
                    make_observation(
                        topic_id=experiment.topic_id,
                        experiment_id=experiment.id,
                        method_version_id=experiment.method_version_id,
                        process_step_id=payload.process_step_id,
                        step_name="PHREEQC simulation",
                        name=key,
                        value=value,
                        unit={
                            "temperature_c": "degC",
                            "input_pH": "pH",
                            "calculated_pH": "pH",
                        }.get(key),
                        source_type="SIMULATION",
                        source_id=f"simulation-run:{run.id}:{key}",
                        review_status="COMPUTED",
                    )
                )
        db.commit()
        db.refresh(run)
        return {
            "status": "completed",
            "tool_id": tool.tool_id,
            "simulation_run_id": run.id,
            "result": run.result_json,
            "validation": validation,
            "provenance": {
                "input": parameters,
                "model_id": model_id,
                "tool_version": tool.version,
            },
        }

    return adapter.persist(result, persist_phreeqc_result)
