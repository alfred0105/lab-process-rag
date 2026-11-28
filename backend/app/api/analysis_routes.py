"""Measurement analysis, tool readiness, and reviewed observation API routes."""

import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db.database import DATA_ROOT, ROOT, get_db
from app.db.models import (
    Experiment,
    MaterialAnalysisRun,
    MeasurementReviewEvent,
    ResearchTopic,
    ScientificObservation,
)
from app.schemas.core import (
    AnalysisExplanation,
    MeasurementReviewRequest,
)
from app.services.artifacts import artifact_manifest, read_verified_artifact
from app.services.llm import (
    AISettings,
    LLMUnavailable,
    configured_provider,
    inference_semaphore,
)
from app.services.material_analysis.phase_match import (
    ReferenceDatabaseUnavailable,
    match_xrd_phases,
)
from app.services.material_analysis.service import (
    AnalysisInputError,
    convert_xrd_result_axis,
    sha256 as sha256_bytes,
)
from app.services.scientific_data import classify_analysis_source, make_observation
from app.services.tool_adapters import MaterialAnalysisAdapter
from app.services.tool_registry import (
    ResultValidator,
    ToolExecutor,
    ToolRegistry,
    ValidationGate,
)

# 분석 파일은 별도 경로에 보관하며 원본과 파생 결과를 검증된 manifest로 연결한다.
router = APIRouter()
ANALYSIS_ROOT = DATA_ROOT / "material-analysis"
MAX_ANALYSIS_UPLOAD_BYTES = 25 * 1024 * 1024










def serialize_analysis(item: MaterialAnalysisRun):
    history = item.review_events or []
    initial_review_status = (
        "COMPUTED" if item.analysis_status == "completed" else "PENDING"
    )
    return {
        "id": item.id,
        "experiment_id": item.experiment_id,
        "topic_id": item.topic_id,
        "process_step_id": item.process_step_id,
        "result_key": item.result_key,
        "analysis_status": item.analysis_status,
        "review_status": history[-1].review_status
        if history
        else initial_review_status,
        "review_history": [
            {
                "status": event.review_status,
                "reviewer": event.reviewer,
                "opinion": event.opinion,
                "reason": event.reason,
                "created_at": event.created_at.isoformat() + "Z",
            }
            for event in history
        ],
        "modality": item.modality,
        "tool_id": item.tool_id,
        "filename": item.filename,
        "sha256": item.sha256,
        "created_at": item.created_at.isoformat() + "Z",
        "demo": bool((item.result_json or {}).get("demo_data")),
        "result": item.result_json,
    }


@router.get("/analysis/runs")
def analysis_runs(topic_id: int, db: Session = Depends(get_db)):
    return [
        serialize_analysis(item)
        for item in db.query(MaterialAnalysisRun)
        .filter(MaterialAnalysisRun.topic_id == topic_id)
        .order_by(MaterialAnalysisRun.id.desc())
        .limit(50)
        .all()
    ]


@router.post("/analysis/runs/{run_id}/review")
def review_analysis_run(
    run_id: int,
    topic_id: int = Query(..., gt=0),
    payload: MeasurementReviewRequest = ...,
    db: Session = Depends(get_db),
):
    item = db.query(MaterialAnalysisRun).filter_by(id=run_id, topic_id=topic_id).first()
    if not item:
        raise HTTPException(404, "Analysis run not found")
    if item.analysis_status != "completed":
        raise HTTPException(409, "Only computed analysis results can be reviewed")
    previous = (
        item.review_events[-1].review_status
        if item.review_events
        else ("COMPUTED" if item.analysis_status == "completed" else "PENDING")
    )
    if payload.review_status in {"ACCEPTED", "REJECTED"} and previous != "REVIEWED":
        raise HTTPException(
            409, "Review a computed result before accepting or rejecting it"
        )
    if previous == "ACCEPTED" and payload.review_status == "ACCEPTED":
        raise HTTPException(
            409, "This result is already accepted; record REVIEWED to reopen it first"
        )
    if previous == "REJECTED" and payload.review_status == "REJECTED":
        raise HTTPException(
            409,
            "This result is already rejected; record REVIEWED before a new decision",
        )
    event = MeasurementReviewEvent(
        analysis_run_id=item.id,
        review_status=payload.review_status,
        reviewer=payload.reviewer.strip(),
        opinion=payload.opinion.strip(),
        reason=payload.reason.strip(),
        tool_id=item.tool_id,
        tool_version=str(
            (item.result_json or {}).get("algorithm_version")
            or (item.result_json or {}).get("tool_version")
            or "unknown"
        ),
        original_file_hash=item.sha256,
        settings_json=(item.result_json or {}).get("parameters", {}),
    )
    db.add(event)
    for observation in (
        db.query(ScientificObservation).filter_by(analysis_run_id=item.id).all()
    ):
        observation.review_status = payload.review_status
    db.commit()
    db.refresh(item)
    return serialize_analysis(item)


@router.get("/data/observations")
def scientific_observations(
    topic_id: int,
    review_status: str | None = Query(None),
    db: Session = Depends(get_db),
):
    query = db.query(ScientificObservation).filter(
        ScientificObservation.topic_id == topic_id
    )
    if review_status:
        if review_status not in {
            "PENDING",
            "COMPUTED",
            "REVIEWED",
            "ACCEPTED",
            "REJECTED",
        }:
            raise HTTPException(422, "Unknown scientific review status")
        query = query.filter(ScientificObservation.review_status == review_status)
    return [
        {
            "id": item.id,
            "experiment_id": item.experiment_id,
            "topic_id": item.topic_id,
            "method_version_id": item.method_version_id,
            "process_step_id": item.process_step_id,
            "parameter_id": item.parameter_id,
            "material_id": item.material_id,
            "original_value": item.original_value,
            "original_unit": item.original_unit,
            "normalized_value": item.normalized_value,
            "normalized_unit": item.normalized_unit,
            "value_type": item.value_type,
            "measurement_uncertainty": item.measurement_uncertainty,
            "replicate_id": item.replicate_id,
            "source_type": item.source_type,
            "source_id": item.source_id,
            "analysis_run_id": item.analysis_run_id,
            "review_status": item.review_status,
            "normalization_error": item.normalization_error,
            "created_at": item.created_at.isoformat() + "Z",
        }
        for item in query.order_by(ScientificObservation.id).limit(2000).all()
    ]


@router.get("/optimization/observations/approved")
def approved_optimization_observations(topic_id: int, db: Session = Depends(get_db)):
    rows = (
        db.query(ScientificObservation)
        .filter(
            ScientificObservation.topic_id == topic_id,
            ScientificObservation.review_status == "ACCEPTED",
            ScientificObservation.source_type.in_(
                ["LAB_RECORD", "LAB_RESULT", "ANALYSIS_OUTPUT"]
            ),
            ScientificObservation.normalization_error.is_(None),
            ScientificObservation.normalized_value.is_not(None),
        )
        .order_by(ScientificObservation.id)
        .all()
    )
    inputs = {
        item.experiment_id
        for item in rows
        if item.source_type == "LAB_RECORD" and item.experiment_id is not None
    }
    outcomes = {
        item.experiment_id
        for item in rows
        if item.source_type in {"LAB_RESULT", "ANALYSIS_OUTPUT"}
        and item.experiment_id is not None
    }
    paired = sorted(inputs & outcomes)
    readiness = (
        "candidate_pairs_available"
        if len(paired) >= 2
        else "insufficient_approved_observations"
    )
    return {
        "status": readiness,
        "paired_experiment_ids": paired,
        "observations": [
            {
                "id": item.id,
                "experiment_id": item.experiment_id,
                "method_version_id": item.method_version_id,
                "process_step_id": item.process_step_id,
                "parameter_id": item.parameter_id,
                "value": item.normalized_value,
                "unit": item.normalized_unit,
                "uncertainty": item.measurement_uncertainty,
                "replicate_id": item.replicate_id,
                "source_type": item.source_type,
                "role": "input_condition"
                if item.source_type == "LAB_RECORD"
                else "outcome",
                "source_id": item.source_id,
                "analysis_run_id": item.analysis_run_id,
            }
            for item in rows
        ],
        "notice": "Only accepted real lab conditions and measured/computed lab outcomes are returned as separate roles. Candidate pairs require at least two experiments; model fitness is not implied.",
    }


@router.post("/data/observations/{observation_id}/review")
def review_scientific_observation(
    observation_id: int,
    topic_id: int = Query(..., gt=0),
    payload: MeasurementReviewRequest = ...,
    db: Session = Depends(get_db),
):
    item = (
        db.query(ScientificObservation)
        .filter_by(id=observation_id, topic_id=topic_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Scientific observation not found")
    previous = item.review_events[-1].review_status if item.review_events else "PENDING"
    if payload.review_status in {"ACCEPTED", "REJECTED"} and previous != "REVIEWED":
        raise HTTPException(
            409, "Review this observation before accepting or rejecting it"
        )
    if payload.review_status == "ACCEPTED" and item.source_type not in {
        "LAB_RECORD",
        "LAB_RESULT",
        "ANALYSIS_OUTPUT",
    }:
        raise HTTPException(
            422,
            "Only real lab conditions or their measured/computed lab outcomes can be approved for optimization",
        )
    event = MeasurementReviewEvent(
        observation_id=item.id,
        review_status=payload.review_status,
        reviewer=payload.reviewer.strip(),
        opinion=payload.opinion.strip(),
        reason=payload.reason.strip(),
        tool_id="normalized-observation",
        tool_version="pint-normalization-v1",
        original_file_hash="",
        settings_json={
            "parameter_id": item.parameter_id,
            "normalization_error": item.normalization_error,
        },
    )
    item.review_status = payload.review_status
    db.add(event)
    db.commit()
    db.refresh(item)
    return {
        "observation_id": item.id,
        "review_status": item.review_status,
        "review_event_id": event.id,
        "review_history": [
            {
                "status": row.review_status,
                "reviewer": row.reviewer,
                "opinion": row.opinion,
                "reason": row.reason,
                "created_at": row.created_at.isoformat() + "Z",
            }
            for row in item.review_events
        ],
    }


def _analysis_run_for_topic(db: Session, run_id: int, topic_id: int):
    item = db.query(MaterialAnalysisRun).filter_by(id=run_id, topic_id=topic_id).first()
    if not item:
        raise HTTPException(404, "Analysis run not found")
    return item


def _analysis_file(db: Session, run_id: int, topic_id: int, artifact: bool):
    item = _analysis_run_for_topic(db, run_id, topic_id)
    relative = item.artifact_path if artifact else item.original_path
    if artifact and not relative:
        raise HTTPException(404, "This run has no derived artifact")
    stored = Path(relative)
    path = stored if stored.is_absolute() else ROOT / stored
    lexical = path.absolute()
    root_lexical = ANALYSIS_ROOT.absolute()
    try:
        relative_parts = lexical.relative_to(root_lexical).parts
    except ValueError as exc:
        raise HTTPException(404, "Analysis file not found") from exc
    cursor = root_lexical
    for part in relative_parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise HTTPException(409, "Analysis artifact path contains a symlink")
    provenance = (item.result_json or {}).get("analysis_provenance") or {}
    pending_provenance = (item.result_json or {}).get("provenance") or {}
    manifest = provenance.get(
        "derived_artifact" if artifact else "original_artifact"
    ) or (None if artifact else pending_provenance.get("original_artifact"))
    if not manifest:
        # Older runs predate manifests. Keep legacy files readable only after
        # the same containment and file-type checks; newly written runs fail
        # closed on hash/size mismatch below.
        resolved = path.resolve()
        if ANALYSIS_ROOT.resolve() not in resolved.parents or not resolved.is_file():
            raise HTTPException(404, "Analysis file not found")
        return resolved
    try:
        verified = read_verified_artifact(
            path=path, root=ANALYSIS_ROOT, manifest=manifest
        )
    except (OSError, ValueError) as exc:
        raise HTTPException(
            409, "Analysis artifact failed its integrity check"
        ) from exc
    return path, verified, manifest


@router.post("/analysis/runs/{run_id}/convert-axis")
def convert_analysis_xrd_axis(
    run_id: int,
    topic_id: int = Query(..., gt=0),
    target_axis: str = Form(...),
    wavelength_angstrom: float | None = Form(None),
    db: Session = Depends(get_db),
):
    """Persist an immutable, provenance-linked XRD coordinate conversion."""
    source = _analysis_run_for_topic(db, run_id, topic_id)
    if not source:
        raise HTTPException(404, "Analysis run not found")
    if source.modality.lower() != "xrd" or source.analysis_status != "completed":
        raise HTTPException(422, "Axis conversion requires a completed XRD analysis")
    _analysis_file(
        db, run_id, topic_id, False
    )  # Verify the retained source file before deriving a new run.
    source_result = source.result_json or {}
    provenance = source_result.get("analysis_provenance") or {}
    source_axis = source_result.get("x_unit") or (
        provenance.get("parameters") or {}
    ).get("xrd_x_unit")
    try:
        converted = convert_xrd_result_axis(
            source_result, source_axis, target_axis, wavelength_angstrom
        )
    except (AnalysisInputError, TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    definition = ToolRegistry().get(source.tool_id)
    if not definition:
        raise HTTPException(409, "The source XRD analysis tool is no longer registered")
    converted_parameters = {
        "xrd_source_axis": source_axis,
        "xrd_target_axis": target_axis,
        "wavelength_angstrom": converted["axis_conversion"]["wavelength_angstrom"],
    }
    for existing in (
        db.query(MaterialAnalysisRun)
        .filter_by(
            topic_id=topic_id,
            experiment_id=source.experiment_id,
            modality="xrd",
            sha256=source.sha256,
            analysis_status="completed",
        )
        .order_by(MaterialAnalysisRun.id.desc())
        .all()
    ):
        existing_provenance = (existing.result_json or {}).get(
            "analysis_provenance"
        ) or {}
        if (
            existing_provenance.get("derived_from_analysis_run_id") == source.id
            and existing_provenance.get("algorithm_version") == definition.version
            and existing_provenance.get("parameters") == converted_parameters
        ):
            return serialize_analysis(existing)
    new_key = uuid.uuid4().hex
    converted_provenance = {
        **provenance,
        "analysis_run_key": new_key,
        "source_type": provenance.get("source_type", "LAB_RESULT"),
        "parent_data_ids": list(
            dict.fromkeys(
                [
                    *(provenance.get("parent_data_ids") or []),
                    f"analysis-run:{source.id}",
                ]
            )
        ),
        "tool_id": source.tool_id,
        "tool_version": definition.version,
        "algorithm_version": definition.version,
        "parameters": converted_parameters,
        "validation": {
            "valid": True,
            "status": "VALIDATED",
            "checks": [
                "finite coordinates",
                "physical Bragg-law domain",
                "source axis matches saved result",
            ],
        },
        "review_status": "COMPUTED",
        "derived_from_analysis_run_id": source.id,
    }
    converted["analysis_provenance"] = converted_provenance
    converted["review_required"] = True
    item = MaterialAnalysisRun(
        topic_id=source.topic_id,
        experiment_id=source.experiment_id,
        process_step_id=source.process_step_id,
        result_key=f"{source.result_key or 'xrd'}:{target_axis}:{new_key[:8]}",
        modality="xrd",
        tool_id=source.tool_id,
        filename=source.filename,
        sha256=source.sha256,
        original_path=source.original_path,
        artifact_path=None,
        result_json=converted,
        analysis_status="completed",
    )
    db.add(item)
    try:
        db.commit()
        db.refresh(item)
    except Exception:
        db.rollback()
        raise
    return serialize_analysis(item)


@router.get("/analysis/runs/{run_id}/original")
def analysis_original(
    run_id: int, topic_id: int = Query(..., gt=0), db: Session = Depends(get_db)
):
    saved = _analysis_file(db, run_id, topic_id, False)
    if isinstance(saved, tuple):
        path, data, manifest = saved
        from fastapi.responses import Response

        return Response(
            data,
            media_type=manifest.get("content_type"),
            headers={
                "Content-Disposition": f'attachment; filename="{Path(path).name}"'
            },
        )
    return FileResponse(saved, filename=Path(saved).name)


@router.get("/analysis/runs/{run_id}/mask")
def analysis_mask(
    run_id: int, topic_id: int = Query(..., gt=0), db: Session = Depends(get_db)
):
    saved = _analysis_file(db, run_id, topic_id, True)
    if isinstance(saved, tuple):
        path, data, manifest = saved
        from fastapi.responses import Response

        return Response(
            data,
            media_type=manifest.get("content_type", "image/png"),
            headers={"Content-Disposition": f'inline; filename="{Path(path).name}"'},
        )
    return FileResponse(saved, media_type="image/png", filename=Path(saved).name)


@router.post("/analysis/runs/{run_id}/phase-match")
async def analysis_phase_match(
    run_id: int,
    topic_id: int = Query(..., gt=0),
    formulas: str = Form(""),
    elements: str = Form(""),
    wavelength_angstrom: float = Form(1.5406),
    tolerance_degrees: float = Form(0.3),
    db: Session = Depends(get_db),
):
    item = _analysis_run_for_topic(db, run_id, topic_id)
    if not item:
        raise HTTPException(404, "Analysis run not found")
    if item.modality.lower() != "xrd":
        raise HTTPException(
            422, "Reference phase matching is available for XRD runs only"
        )
    saved = _analysis_file(db, run_id, topic_id, False)
    path, data, _manifest = (
        saved if isinstance(saved, tuple) else (saved, saved.read_bytes(), {})
    )
    try:
        return await match_xrd_phases(
            data,
            [value.strip() for value in formulas.split(",") if value.strip()],
            wavelength_angstrom,
            tolerance_degrees,
            [value.strip() for value in elements.split(",") if value.strip()],
        )
    except AnalysisInputError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ReferenceDatabaseUnavailable as exc:
        raise HTTPException(
            502,
            "The public COD reference database could not provide usable reference structures. Retry later or review the original XRD pattern.",
        ) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(
            502,
            "The public COD reference database could not be reached. Retry later or review the original XRD pattern.",
        ) from exc


@router.post("/analysis/runs/{run_id}/explain")
def explain_analysis_run(
    run_id: int,
    topic_id: int = Query(..., gt=0),
    language: str = Query("ko", pattern="^(ko|en)$"),
    db: Session = Depends(get_db),
):
    item = _analysis_run_for_topic(db, run_id, topic_id)
    if not item:
        raise HTTPException(404, "Analysis run not found")
    if item.analysis_status != "completed":
        raise HTTPException(
            409, "This measurement is waiting for its specialist format adapter"
        )
    settings = AISettings.from_environment()
    try:
        provider = configured_provider(settings)
    except ValueError as exc:
        raise HTTPException(503, str(exc))
    if provider is None:
        raise HTTPException(
            503,
            "Local AI is disabled. Set AI_PROVIDER=ollama to enable Gemma explanations.",
        )
    semaphore = inference_semaphore()
    if not semaphore.acquire(timeout=2.0):
        raise HTTPException(
            503,
            "The local model is busy. Please retry shortly.",
            headers={"Retry-After": "2"},
        )
    try:
        safe_result = {
            key: value for key, value in item.result_json.items() if key != "filename"
        }
        raw = provider.explain_analysis(
            {
                "modality": item.modality,
                "tool_id": item.tool_id,
                "analysis": safe_result,
                "response_language": language,
            }
        )
    except LLMUnavailable as exc:
        raise HTTPException(502, str(exc))
    finally:
        semaphore.release()
    try:
        explanation = AnalysisExplanation.model_validate(raw)
    except Exception as exc:
        raise HTTPException(
            502, "Gemma explanation failed its safe-output schema."
        ) from exc
    return {
        "analysis_run_id": item.id,
        "model": settings.ollama_model,
        "explanation": explanation.model_dump(mode="json"),
        "notice": "Gemma drafted this explanation from computed measurements. It is not a measurement, phase identification, or causal finding; review it before use.",
    }


@router.post("/analysis/run")
async def create_analysis_run(
    file: UploadFile = File(...),
    modality: str = Form(...),
    topic_id: int = Form(...),
    experiment_id: int | None = Form(None),
    tool_id: str | None = Form(None),
    result_key: str | None = Form(None),
    process_step_id: int | None = Form(None),
    xrd_x_unit: str = Form("2theta_deg"),
    afm_height_unit: str = Form("nm"),
    pixel_size_nm: float = Form(1.0),
    foreground: str = Form("bright"),
    db: Session = Depends(get_db),
):
    filename = Path(file.filename or "upload").name
    if not db.get(ResearchTopic, topic_id):
        raise HTTPException(404, "Research topic not found")
    linked_experiment = None
    if experiment_id is not None:
        linked_experiment = db.get(Experiment, experiment_id)
        if not linked_experiment:
            raise HTTPException(404, "Experiment not found")
        if linked_experiment.topic_id != topic_id:
            raise HTTPException(
                422, "Analysis experiment belongs to another research topic"
            )
        if process_step_id is not None and not any(
            step.id == process_step_id for step in linked_experiment.steps
        ):
            raise HTTPException(
                422, "Analysis step does not belong to the linked experiment"
            )
    data = await file.read(MAX_ANALYSIS_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(400, "Uploaded analysis file is empty")
    if len(data) > MAX_ANALYSIS_UPLOAD_BYTES:
        raise HTTPException(413, "Analysis files are limited to 25 MiB in this pilot")
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    parameters = {
        "modality": modality.lower(),
        "xrd_x_unit": xrd_x_unit,
        "afm_height_unit": afm_height_unit,
        "pixel_size_nm": pixel_size_nm,
        "foreground": foreground,
    }
    source_hash = sha256_bytes(data)
    candidate_tool = {
        "xrd": "xrd.local_peaks.v1",
        "afm": "afm.plane_level_roughness.v1",
        "sem": "microscopy.otsu_components.v1",
        "tem": "microscopy.otsu_components.v1",
    }.get(modality.lower())
    if candidate_tool is None:
        raise HTTPException(422, "Unsupported measurement modality")
    # A matching hash/settings may be reused only inside the same research topic.
    # Each topic still receives its own run record and ownership lineage.
    previous = (
        db.query(MaterialAnalysisRun)
        .filter_by(
            topic_id=topic_id,
            experiment_id=experiment_id,
            modality=modality.lower(),
            sha256=source_hash,
            tool_id=candidate_tool,
            analysis_status="completed",
        )
        .order_by(MaterialAnalysisRun.id.desc())
        .all()
    )
    for saved in previous:
        provenance = (saved.result_json or {}).get("analysis_provenance", {})
        definition = ToolRegistry().get(candidate_tool)
        if (
            provenance.get("algorithm_version") == definition.version
            and provenance.get("parameters") == parameters
        ):
            return serialize_analysis(saved)
    adapter = MaterialAnalysisAdapter()
    executor = ToolExecutor(ToolRegistry())
    analysis_run_id = uuid.uuid4().hex
    original_dir = ANALYSIS_ROOT / "originals"
    artifact_dir = ANALYSIS_ROOT / "artifacts"
    original_dir.mkdir(parents=True, exist_ok=True)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower()
    original_path = original_dir / f"{analysis_run_id}{suffix}"
    artifact_path = None

    def validate_fresh_gate(checked, prepared):
        definition = ToolRegistry().get(candidate_tool)
        gate = ValidationGate.validate(
            {
                "readiness": "READY",
                "execution_policy": definition.execution_policy
                if definition
                else "review_required",
            },
            approval_granted=True,
        )
        if not gate["allowed"]:
            raise HTTPException(
                409, {"reason": "analysis_execution_blocked", "validation_gate": gate}
            )

    def persist_analysis(output):
        nonlocal artifact_path
        definition = ToolRegistry().get(output.tool_id)
        if not definition:
            raise HTTPException(
                501, "Analyzer output has no registered tool definition"
            )
        if tool_id and tool_id != output.tool_id:
            raise HTTPException(
                501,
                detail=f"The selected analysis tool '{tool_id}' is not connected for this modality yet. Choose an available tool or connect its adapter first.",
            )
        output_validation = ResultValidator.validate(definition, output.result)
        if not output_validation["valid"]:
            raise HTTPException(
                422,
                {
                    "reason": "analysis_output_failed_validation",
                    "validation": output_validation,
                },
            )
        original_path.write_bytes(data)
        source_type = classify_analysis_source(
            linked_experiment, demo_data=bool((output.result or {}).get("demo_data"))
        )
        finished = datetime.now(timezone.utc).replace(tzinfo=None)
        parent_ids = [f"uploaded-file-sha256:{source_hash}"] + (
            [f"experiment:{linked_experiment.id}"] if linked_experiment else []
        )
        result = {
            **output.result,
            "analysis_provenance": {
                "experiment_id": experiment_id,
                "topic_id": topic_id,
                "analysis_run_key": analysis_run_id,
                "method_version_id": linked_experiment.method_version_id
                if linked_experiment
                else None,
                "process_step_id": process_step_id,
                "source_type": source_type,
                "original_sha256": source_hash,
                "parent_data_ids": parent_ids,
                "tool_id": output.tool_id,
                "tool_version": definition.version,
                "algorithm_version": definition.version,
                "parameters": parameters,
                "validation": output_validation,
                "review_status": "COMPUTED",
                "started_at": started.isoformat() + "Z",
                "finished_at": finished.isoformat() + "Z",
            },
        }
        result["analysis_provenance"]["original_artifact"] = artifact_manifest(
            data=data,
            path=original_path,
            root=ANALYSIS_ROOT,
            artifact_id=f"{analysis_run_id}:original",
            artifact_type="measurement_original",
            source_run_id=analysis_run_id,
            parent_data_ids=parent_ids,
            tool_id=output.tool_id,
            tool_version=definition.version,
            parameters=parameters,
            source_type=source_type,
            validation_status="INPUT_ACCEPTED",
            review_status="PENDING",
        )
        if output.artifact and output.artifact_extension:
            artifact_path = (
                artifact_dir / f"{analysis_run_id}.{output.artifact_extension}"
            )
            artifact_path.write_bytes(output.artifact)
            result["analysis_provenance"]["derived_artifact"] = artifact_manifest(
                data=output.artifact,
                path=artifact_path,
                root=ANALYSIS_ROOT,
                artifact_id=f"{analysis_run_id}:derived",
                artifact_type="analysis_visualization",
                source_run_id=analysis_run_id,
                parent_data_ids=[f"{analysis_run_id}:original"],
                tool_id=output.tool_id,
                tool_version=definition.version,
                parameters=parameters,
                source_type="ANALYSIS_OUTPUT",
                validation_status="VALIDATED",
                review_status="COMPUTED",
                content_type="image/png"
                if output.artifact_extension.lower() == "png"
                else None,
            )
            result = {
                **result,
                "mask_url": f"/api/analysis/runs/{analysis_run_id}/mask?topic_id={topic_id}",
            }
        item = MaterialAnalysisRun(
            experiment_id=experiment_id,
            topic_id=topic_id,
            modality=modality.lower(),
            tool_id=output.tool_id,
            filename=filename,
            sha256=source_hash,
            original_path=str(original_path),
            artifact_path=str(artifact_path) if artifact_path else None,
            result_json=result,
            analysis_status="completed",
            result_key=result_key,
            process_step_id=process_step_id,
        )
        db.add(item)
        try:
            db.flush()
            step_name = (
                next(
                    (
                        step.name
                        for step in linked_experiment.steps
                        if step.id == process_step_id
                    ),
                    "measurement analysis",
                )
                if linked_experiment
                else "measurement analysis"
            )
            for key, value in output.result.items():
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and math.isfinite(float(value))
                ):
                    unit = (
                        output.result.get("height_unit")
                        if key
                        in {
                            "Sa",
                            "Sq",
                            "Sz",
                            "height_min_leveled",
                            "height_max_leveled",
                        }
                        else "nm"
                        if key.startswith("component_area_nm2")
                        else None
                    )
                    db.add(
                        make_observation(
                            topic_id=topic_id,
                            experiment_id=experiment_id,
                            method_version_id=linked_experiment.method_version_id
                            if linked_experiment
                            else None,
                            process_step_id=process_step_id,
                            step_name=step_name,
                            name=key,
                            value=value,
                            unit=unit,
                            source_type=source_type,
                            source_id=f"analysis-run:{item.id}:{key}",
                            analysis_run_id=item.id,
                            review_status="COMPUTED",
                        )
                    )
            db.commit()
            db.refresh(item)
        except Exception:
            db.rollback()
            original_path.unlink(missing_ok=True)
            if artifact_path:
                artifact_path.unlink(missing_ok=True)
            raise
        return serialize_analysis(item)

    try:
        # The user explicitly submitted the measurement for analysis. This
        # authorizes computation, not scientific acceptance of its interpretation.
        return executor.execute_adapter(
            adapter,
            {"data": data, "modality": modality, "filename": filename, **parameters},
            persist_analysis,
            before_execute=validate_fresh_gate,
        )
    except AnalysisInputError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/analysis/pending")
async def save_pending_analysis(
    file: UploadFile = File(...),
    modality: str = Form(...),
    topic_id: int = Form(...),
    experiment_id: int = Form(...),
    tool_id: str = Form(...),
    result_key: str = Form(...),
    process_step_id: int | None = Form(None),
    xrd_x_unit: str | None = Form(None),
    afm_height_unit: str | None = Form(None),
    pixel_size_nm: float | None = Form(None),
    foreground: str = Form("bright"),
    db: Session = Depends(get_db),
):
    filename = Path(file.filename or "measurement").name
    if not db.get(ResearchTopic, topic_id):
        raise HTTPException(404, "Research topic not found")
    experiment = db.get(Experiment, experiment_id)
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.topic_id != topic_id:
        raise HTTPException(
            422, "Analysis experiment belongs to another research topic"
        )
    if process_step_id is not None and not any(
        step.id == process_step_id for step in experiment.steps
    ):
        raise HTTPException(
            422, "Analysis step does not belong to the linked experiment"
        )
    data = await file.read(MAX_ANALYSIS_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(400, "Uploaded analysis file is empty")
    if len(data) > MAX_ANALYSIS_UPLOAD_BYTES:
        raise HTTPException(413, "Analysis files are limited to 25 MiB in this pilot")
    run_id = uuid.uuid4().hex
    original_dir = ANALYSIS_ROOT / "originals"
    original_dir.mkdir(parents=True, exist_ok=True)
    original_path = original_dir / f"{run_id}{Path(filename).suffix.lower()}"
    original_path.write_bytes(data)
    parameters = {}
    if xrd_x_unit is not None:
        parameters["xrd_x_unit"] = xrd_x_unit
    if afm_height_unit is not None:
        parameters["afm_height_unit"] = afm_height_unit
    if pixel_size_nm is not None:
        parameters["pixel_size_nm"] = pixel_size_nm
    if foreground in {"bright", "dark"}:
        parameters["foreground"] = foreground
    definition = ToolRegistry().get(tool_id)
    source_type = classify_analysis_source(experiment, demo_data=False)
    pending_manifest = artifact_manifest(
        data=data,
        path=original_path,
        root=ANALYSIS_ROOT,
        artifact_id=f"{run_id}:original",
        artifact_type="measurement_original",
        source_run_id=run_id,
        parent_data_ids=[f"experiment:{experiment_id}"],
        tool_id=tool_id,
        tool_version=definition.version if definition else "unregistered",
        parameters=parameters,
        source_type=source_type,
        validation_status="PENDING_ADAPTER",
        review_status="PENDING",
    )
    item = MaterialAnalysisRun(
        experiment_id=experiment_id,
        topic_id=topic_id,
        process_step_id=process_step_id,
        result_key=result_key.strip(),
        modality=modality.lower(),
        tool_id=tool_id,
        filename=filename,
        sha256=sha256_bytes(data),
        original_path=str(original_path),
        result_json={
            "analysis_status": "pending",
            "notice": "Original measurement saved. The selected specialist format adapter is not connected yet.",
            "provenance": {
                "parameters": parameters,
                "source_type": source_type,
                "parent_data_ids": [f"experiment:{experiment_id}"],
                "original_artifact": pending_manifest,
            },
        },
        analysis_status="pending",
    )
    db.add(item)
    try:
        db.commit()
        db.refresh(item)
    except Exception:
        db.rollback()
        original_path.unlink(missing_ok=True)
        raise
    return serialize_analysis(item)
