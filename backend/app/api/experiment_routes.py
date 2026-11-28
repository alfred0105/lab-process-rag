"""Research-topic, method-version, and experiment record API routes."""

from datetime import datetime, timezone
from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.experiment_serialization import (
    experiment_query as exp_query,
    serialize_experiment as serialize_exp,
)
from app.db.database import ROOT, get_db
from app.db.models import (
    Experiment,
    ExperimentAttachment,
    ExperimentEnvironmentRecord,
    ExperimentMaterial,
    ExperimentMethod,
    ExperimentResult,
    FailureObservation,
    MethodVersion,
    ProcessStageExperiment,
    ProcessStep,
    ProcessStepLog,
    ProcessVariable,
    ResearchMaterial,
    ResearchTopic,
)
from app.schemas.core import (
    ExperimentIn,
    ExperimentMaterialIn,
    MethodIn,
    ProcessVariableUpdate,
    ResearchMaterialIn,
    ResearchTopicIn,
    StageExperimentIn,
    StepLogIn,
)
from app.services.demo import seed_demo
from app.services.experiment.compare import compare
from app.services.failure_analysis.service import analyze

# 연구·방법·실험 기록 API는 기존 URL 계약을 유지하며 별도 라우터에 모은다.
router = APIRouter()
ATTACHMENTS_ROOT = ROOT / "data" / "experiment-attachments"
MAX_EXPERIMENT_IMAGE_BYTES = 15 * 1024 * 1024


def serialize_method(method):
    versions = []
    for version in method.versions:
        versions.append(
            {
                "id": version.id,
                "version_number": version.version_number,
                "version_label": version.version_label,
                "parent_version_id": version.parent_version_id,
                "process_map": version.process_map,
                "condition_definitions": version.condition_definitions,
                "material_definitions": version.material_definitions,
                "created_at": version.created_at.isoformat() + "Z",
            }
        )
    return {
        "id": method.id,
        "topic_id": method.topic_id,
        "name": method.name,
        "description": method.description,
        "category": method.category,
        "versions": versions,
    }


def create_exp(db, payload):
    selected_version = None
    if payload.method_version_id is not None:
        selected_version = db.get(MethodVersion, payload.method_version_id)
        if not selected_version:
            raise HTTPException(404, "Method version not found")
        if (
            payload.topic_id is not None
            and selected_version.method.topic_id != payload.topic_id
        ):
            raise HTTPException(422, "Method does not belong to the selected topic")
        payload.topic_id = selected_version.method.topic_id
    code = payload.code or f"EXP-{(db.query(Experiment).count() + 1):03d}"
    if db.query(Experiment).filter_by(code=code).first():
        raise HTTPException(409, "Experiment code already exists")
    run_number = None
    if selected_version:
        version_ids = [
            row[0]
            for row in db.query(MethodVersion.id)
            .filter_by(method_id=selected_version.method_id)
            .all()
        ]
        existing_numbers = (
            [
                row[0]
                for row in db.query(Experiment.method_run_number)
                .filter(
                    Experiment.method_version_id.in_(version_ids),
                    Experiment.method_run_number.is_not(None),
                )
                .all()
            ]
            if version_ids
            else []
        )
        run_number = max(existing_numbers, default=0) + 1
    e = Experiment(
        code=code,
        name=payload.name,
        target=payload.target,
        date=payload.date,
        duration_minutes=payload.duration_minutes,
        operator=payload.operator,
        notes=payload.notes,
        status=payload.status,
        demo=payload.demo,
        topic_id=payload.topic_id,
        method_version_id=payload.method_version_id,
        method_run_number=run_number,
    )
    db.add(e)
    db.flush()
    created_steps = []
    for si, s in enumerate(payload.steps):
        step = ProcessStep(
            experiment_id=e.id,
            name=s.name,
            step_type=s.step_type,
            order_index=s.order_index or si,
            description=s.description,
        )
        db.add(step)
        db.flush()
        created_steps.append(step)
        for v in s.variables:
            db.add(
                ProcessVariable(
                    process_step_id=step.id,
                    name=v.name,
                    value=str(v.value),
                    unit=v.unit,
                    material=v.material,
                    source_type=v.source_type,
                    source_id=v.source_id,
                )
            )
    for m in payload.materials:
        if m.name.strip():
            source = (
                db.get(ResearchMaterial, m.source_material_id)
                if m.source_material_id
                else None
            )
            if m.source_material_id and source is None:
                raise HTTPException(422, "Selected saved material no longer exists")
            db.add(
                ExperimentMaterial(
                    experiment_id=e.id,
                    name=m.name.strip(),
                    amount=str(m.amount),
                    unit=m.unit,
                    role=m.role,
                    lot_number=m.lot_number,
                    supplier=m.supplier,
                    source_material_id=source.id if source else None,
                )
            )
    for r in payload.results:
        db.add(
            ExperimentResult(
                experiment_id=e.id, key=r.key, value=str(r.value), unit=r.unit
            )
        )
    for o in payload.observations:
        db.add(
            FailureObservation(
                experiment_id=e.id,
                category=o.category,
                description=o.description,
                severity=o.severity,
            )
        )
    for record in payload.environment_records:
        if record.step_index >= len(created_steps):
            raise HTTPException(
                status_code=422,
                detail="Environment record references an unknown process step",
            )
        db.add(
            ExperimentEnvironmentRecord(
                experiment_id=e.id,
                process_step_id=created_steps[record.step_index].id,
                phase=record.phase,
                temperature_c=record.temperature_c,
                relative_humidity_percent=record.relative_humidity_percent,
                pressure_kpa=record.pressure_kpa,
                notes=record.notes,
                measured_at=record.measured_at
                or datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
    db.commit()
    return exp_query(db).filter_by(id=e.id).first()


@router.get("/topics")
def topics(db: Session = Depends(get_db)):
    return [
        {
            "id": topic.id,
            "name": topic.name,
            "description": topic.description,
            "methods": [
                serialize_method(method)
                for method in db.query(ExperimentMethod)
                .filter_by(topic_id=topic.id)
                .order_by(ExperimentMethod.id)
                .all()
            ],
            "run_count": db.query(Experiment).filter_by(topic_id=topic.id).count(),
        }
        for topic in db.query(ResearchTopic).order_by(ResearchTopic.name).all()
    ]


@router.post("/topics")
def create_topic(payload: ResearchTopicIn, db: Session = Depends(get_db)):
    if (
        db.query(ResearchTopic)
        .filter(ResearchTopic.name == payload.name.strip())
        .first()
    ):
        raise HTTPException(409, "A topic with this name already exists")
    topic = ResearchTopic(
        name=payload.name.strip(), description=payload.description.strip()
    )
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return {
        "id": topic.id,
        "name": topic.name,
        "description": topic.description,
        "methods": [],
        "run_count": 0,
    }


def serialize_material(item: ResearchMaterial):
    return {
        "id": item.id,
        "topic_id": item.topic_id,
        "topic_name": item.topic.name if item.topic else "",
        "name": item.name,
        "role": item.role,
        "unit": item.unit,
        "supplier": item.supplier,
        "catalog_number": item.catalog_number,
        "notes": item.notes,
    }


@router.get("/materials/catalog")
def material_catalog(db: Session = Depends(get_db)):
    return [
        serialize_material(item)
        for item in db.query(ResearchMaterial)
        .join(ResearchTopic)
        .order_by(ResearchTopic.name, ResearchMaterial.name)
        .all()
    ]


@router.get("/topics/{topic_id}/materials")
def topic_materials(topic_id: int, db: Session = Depends(get_db)):
    if not db.get(ResearchTopic, topic_id):
        raise HTTPException(404, "Research topic not found")
    return [
        serialize_material(item)
        for item in db.query(ResearchMaterial)
        .filter_by(topic_id=topic_id)
        .order_by(ResearchMaterial.name)
        .all()
    ]


@router.post("/topics/{topic_id}/materials")
def save_topic_material(
    topic_id: int, payload: ResearchMaterialIn, db: Session = Depends(get_db)
):
    if not db.get(ResearchTopic, topic_id):
        raise HTTPException(404, "Research topic not found")
    name = payload.name.strip()
    existing = (
        db.query(ResearchMaterial)
        .filter(
            ResearchMaterial.topic_id == topic_id, ResearchMaterial.name.ilike(name)
        )
        .first()
    )
    if existing:
        return serialize_material(existing)
    item = ResearchMaterial(
        topic_id=topic_id,
        name=name,
        role=payload.role.strip(),
        unit=payload.unit.strip(),
        supplier=payload.supplier.strip(),
        catalog_number=payload.catalog_number.strip(),
        notes=payload.notes.strip(),
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return serialize_material(item)


@router.get("/topics/{topic_id}/methods")
def topic_methods(topic_id: int, db: Session = Depends(get_db)):
    topic = db.get(ResearchTopic, topic_id)
    if not topic:
        raise HTTPException(404, "Research topic not found")
    return [
        serialize_method(item)
        for item in db.query(ExperimentMethod)
        .filter_by(topic_id=topic_id)
        .order_by(ExperimentMethod.id)
        .all()
    ]


@router.post("/topics/{topic_id}/methods")
def create_method(topic_id: int, payload: MethodIn, db: Session = Depends(get_db)):
    if not db.get(ResearchTopic, topic_id):
        raise HTTPException(404, "Research topic not found")
    method = ExperimentMethod(
        topic_id=topic_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        category=payload.category,
    )
    db.add(method)
    db.flush()
    version = MethodVersion(
        method_id=method.id,
        version_number=1,
        version_label="1",
        process_map=payload.process_map,
        condition_definitions=payload.condition_definitions,
        material_definitions=payload.material_definitions,
    )
    db.add(version)
    db.commit()
    db.refresh(method)
    return serialize_method(method)


@router.post("/methods/{method_id}/versions")
def create_method_version(
    method_id: int, payload: MethodIn, db: Session = Depends(get_db)
):
    method = db.get(ExperimentMethod, method_id)
    if not method:
        raise HTTPException(404, "Experiment method not found")
    parent = payload.parent_version_id
    if parent is not None and (
        not db.get(MethodVersion, parent)
        or db.get(MethodVersion, parent).method_id != method_id
    ):
        raise HTTPException(422, "Parent version must belong to this method")
    if parent is None:
        raise HTTPException(
            422, "A parent version is required to create a process branch"
        )
    parent_version = db.get(MethodVersion, parent)
    major = parent_version.version_label.split(".")[0]
    minor_numbers = []
    for existing in method.versions:
        parts = existing.version_label.split(".")
        if parts[0] == major and len(parts) > 1 and parts[1].isdigit():
            minor_numbers.append(int(parts[1]))
    version_number = max((v.version_number for v in method.versions), default=0) + 1
    version_label = f"{major}.{max(minor_numbers, default=0) + 1}"
    version = MethodVersion(
        method_id=method.id,
        version_number=version_number,
        version_label=version_label,
        parent_version_id=parent,
        process_map=payload.process_map,
        condition_definitions=payload.condition_definitions,
        material_definitions=payload.material_definitions,
    )
    db.add(version)
    db.commit()
    db.refresh(method)
    return serialize_method(method)


@router.get("/methods/{method_id}/runs")
def method_runs(method_id: int, db: Session = Depends(get_db)):
    if not db.get(ExperimentMethod, method_id):
        raise HTTPException(404, "Experiment method not found")
    method_version_ids = [
        v.id for v in db.query(MethodVersion.id).filter_by(method_id=method_id).all()
    ]
    return [
        serialize_exp(e)
        for e in exp_query(db)
        .filter(Experiment.method_version_id.in_(method_version_ids))
        .order_by(Experiment.id.desc())
        .all()
    ]


@router.get("/experiments")
def experiments(
    topic_id: int | None = None,
    method_version_id: int | None = None,
    db: Session = Depends(get_db),
):
    query = exp_query(db)
    if topic_id is not None:
        query = query.filter(Experiment.topic_id == topic_id)
    if method_version_id is not None:
        query = query.filter(Experiment.method_version_id == method_version_id)
    return [serialize_exp(e) for e in query.order_by(Experiment.id).all()]


@router.post("/experiments")
def add_experiment(payload: ExperimentIn, db: Session = Depends(get_db)):
    return serialize_exp(create_exp(db, payload))


@router.post("/experiments/import")
def import_experiments(payload: list[ExperimentIn], db: Session = Depends(get_db)):
    made = []
    try:
        for item in payload:
            made.append(serialize_exp(create_exp(db, item)))
        return {"imported": len(made), "experiments": made}
    except Exception:
        db.rollback()
        raise


@router.get("/experiments/{experiment_id}")
def experiment(experiment_id: int, db: Session = Depends(get_db)):
    e = exp_query(db).filter_by(id=experiment_id).first()
    if not e:
        raise HTTPException(404, "Experiment not found")
    return serialize_exp(e)


@router.post("/experiments/{experiment_id}/steps/{step_id}/logs")
def add_step_log(
    experiment_id: int, step_id: int, payload: StepLogIn, db: Session = Depends(get_db)
):
    step = (
        db.query(ProcessStep).filter_by(id=step_id, experiment_id=experiment_id).first()
    )
    if not step:
        raise HTTPException(404, "Process step not found in this experiment")
    item = ProcessStepLog(
        experiment_id=experiment_id,
        process_step_id=step_id,
        kind=payload.kind,
        label=payload.label.strip(),
        value=payload.value.strip(),
        unit=payload.unit.strip() if payload.unit else None,
        notes=payload.notes.strip(),
        occurred_at=payload.occurred_at
        or datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db.add(item)
    db.commit()
    return {
        "id": item.id,
        "step_id": step_id,
        "step_name": step.name,
        "kind": item.kind,
        "label": item.label,
        "value": item.value,
        "unit": item.unit,
        "notes": item.notes,
        "occurred_at": item.occurred_at.isoformat() + "Z",
    }


@router.post("/experiments/{experiment_id}/steps/{step_id}/variables")
def add_process_variable(
    experiment_id: int,
    step_id: int,
    payload: ProcessVariableUpdate,
    db: Session = Depends(get_db),
):
    experiment = db.get(Experiment, experiment_id)
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.demo:
        raise HTTPException(422, "Process-value updates are disabled for demo records")
    step = (
        db.query(ProcessStep).filter_by(id=step_id, experiment_id=experiment_id).first()
    )
    if not step:
        raise HTTPException(404, "Process step not found in this experiment")
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, "Enter a process condition name")
    existing = (
        db.query(ProcessVariable)
        .filter(
            ProcessVariable.process_step_id == step_id, ProcessVariable.name.ilike(name)
        )
        .first()
    )
    if existing and str(existing.value).strip():
        raise HTTPException(
            409, "This process value already exists. Existing data was not overwritten."
        )
    if existing:
        existing.value = payload.value.strip()
        existing.unit = payload.unit.strip() if payload.unit else None
        existing.source_type = "user_input"
        existing.source_id = "simulation-input-review"
        item = existing
    else:
        item = ProcessVariable(
            process_step_id=step_id,
            name=name,
            value=payload.value.strip(),
            unit=payload.unit.strip() if payload.unit else None,
            source_type="user_input",
            source_id="simulation-input-review",
        )
        db.add(item)
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "step_id": step_id,
        "step_name": step.name,
        "name": item.name,
        "value": item.value,
        "unit": item.unit,
        "source_type": item.source_type,
        "source_id": item.source_id,
    }


@router.post("/experiments/{experiment_id}/materials")
def add_experiment_material(
    experiment_id: int, payload: ExperimentMaterialIn, db: Session = Depends(get_db)
):
    experiment = db.get(Experiment, experiment_id)
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.demo:
        raise HTTPException(422, "Material updates are disabled for demo records")
    name = payload.name.strip()
    if not name:
        raise HTTPException(
            422, "Enter the exact material name from its label or source record"
        )
    existing = (
        db.query(ExperimentMaterial)
        .filter(
            ExperimentMaterial.experiment_id == experiment_id,
            ExperimentMaterial.name.ilike(name),
        )
        .first()
    )
    if existing:
        raise HTTPException(
            409,
            "This material is already recorded. Edit the existing material entry instead.",
        )
    source = (
        db.get(ResearchMaterial, payload.source_material_id)
        if payload.source_material_id
        else None
    )
    if payload.source_material_id and source is None:
        raise HTTPException(422, "Selected saved material no longer exists")
    item = ExperimentMaterial(
        experiment_id=experiment_id,
        name=name,
        amount=str(payload.amount or "").strip(),
        unit=payload.unit.strip() if payload.unit else None,
        role=payload.role.strip(),
        lot_number=payload.lot_number.strip(),
        supplier=payload.supplier.strip(),
        source_material_id=source.id if source else None,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "name": item.name,
        "amount": item.amount,
        "unit": item.unit,
        "role": item.role,
        "lot_number": item.lot_number,
        "supplier": item.supplier,
    }


@router.delete("/experiments/{experiment_id}/steps/logs/{log_id}")
def delete_step_log(experiment_id: int, log_id: int, db: Session = Depends(get_db)):
    item = (
        db.query(ProcessStepLog)
        .filter_by(id=log_id, experiment_id=experiment_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Process log not found")
    db.delete(item)
    db.commit()
    return {"deleted": log_id}


@router.post("/experiments/{experiment_id}/steps/{step_id}/subexperiments")
def add_stage_experiment(
    experiment_id: int,
    step_id: int,
    payload: StageExperimentIn,
    db: Session = Depends(get_db),
):
    step = (
        db.query(ProcessStep).filter_by(id=step_id, experiment_id=experiment_id).first()
    )
    if not step:
        raise HTTPException(404, "Process step not found in this experiment")
    item = ProcessStageExperiment(
        experiment_id=experiment_id,
        process_step_id=step_id,
        name=payload.name.strip(),
        performed_at=payload.performed_at
        or datetime.now(timezone.utc).replace(tzinfo=None),
        status=payload.status,
        conditions=[value.model_dump() for value in payload.conditions],
        results=[value.model_dump() for value in payload.results],
        notes=payload.notes.strip(),
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "experiment_id": experiment_id,
        "step_id": step_id,
        "step_name": step.name,
        "name": item.name,
        "performed_at": item.performed_at.isoformat() + "Z",
        "status": item.status,
        "conditions": item.conditions,
        "results": item.results,
        "notes": item.notes,
    }


@router.put("/experiments/{experiment_id}/steps/{step_id}/subexperiments/{record_id}")
def update_stage_experiment(
    experiment_id: int,
    step_id: int,
    record_id: int,
    payload: StageExperimentIn,
    db: Session = Depends(get_db),
):
    item = (
        db.query(ProcessStageExperiment)
        .filter_by(id=record_id, experiment_id=experiment_id, process_step_id=step_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Partial experiment not found in this process step")
    item.name = payload.name.strip()
    item.performed_at = payload.performed_at or item.performed_at
    item.status = payload.status
    item.conditions = [value.model_dump() for value in payload.conditions]
    item.results = [value.model_dump() for value in payload.results]
    item.notes = payload.notes.strip()
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "experiment_id": experiment_id,
        "step_id": step_id,
        "step_name": item.step.name,
        "name": item.name,
        "performed_at": item.performed_at.isoformat() + "Z",
        "status": item.status,
        "conditions": item.conditions,
        "results": item.results,
        "notes": item.notes,
    }


@router.delete(
    "/experiments/{experiment_id}/steps/{step_id}/subexperiments/{record_id}"
)
def delete_stage_experiment(
    experiment_id: int, step_id: int, record_id: int, db: Session = Depends(get_db)
):
    item = (
        db.query(ProcessStageExperiment)
        .filter_by(id=record_id, experiment_id=experiment_id, process_step_id=step_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Partial experiment not found in this process step")
    db.delete(item)
    db.commit()
    return {"deleted": record_id}


@router.post("/experiments/{experiment_id}/steps/{step_id}/attachments")
async def attach_step_image(
    experiment_id: int,
    step_id: int,
    file: UploadFile = File(...),
    caption: str = Form(""),
    db: Session = Depends(get_db),
):
    step = (
        db.query(ProcessStep).filter_by(id=step_id, experiment_id=experiment_id).first()
    )
    if not step:
        raise HTTPException(404, "Process step not found in this experiment")
    allowed = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    content_type = (file.content_type or "").lower()
    if content_type not in allowed:
        raise HTTPException(415, "Attach a JPEG, PNG, WebP, or GIF image")
    data = await file.read(MAX_EXPERIMENT_IMAGE_BYTES + 1)
    if not data:
        raise HTTPException(400, "Image file is empty")
    if len(data) > MAX_EXPERIMENT_IMAGE_BYTES:
        raise HTTPException(413, "Experiment images are limited to 15 MiB")
    filename = Path(file.filename or "image").name
    ATTACHMENTS_ROOT.mkdir(parents=True, exist_ok=True)
    stored = ATTACHMENTS_ROOT / f"{uuid.uuid4().hex}{allowed[content_type]}"
    stored.write_bytes(data)
    item = ExperimentAttachment(
        experiment_id=experiment_id,
        process_step_id=step_id,
        filename=filename,
        content_type=content_type,
        stored_path=str(stored.relative_to(ROOT)),
        caption=caption.strip()[:1000],
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return {
        "id": item.id,
        "step_id": step_id,
        "step_name": step.name,
        "filename": item.filename,
        "content_type": item.content_type,
        "caption": item.caption,
        "image_url": f"/api/experiments/attachments/{item.id}/image",
        "created_at": item.created_at.isoformat() + "Z",
    }


@router.get("/experiments/attachments/{attachment_id}/image")
def experiment_attachment_image(attachment_id: int, db: Session = Depends(get_db)):
    item = db.get(ExperimentAttachment, attachment_id)
    if not item:
        raise HTTPException(404, "Experiment image not found")
    path = (ROOT / item.stored_path).resolve()
    if ATTACHMENTS_ROOT.resolve() not in path.parents or not path.is_file():
        raise HTTPException(404, "Experiment image not found")
    return FileResponse(
        path,
        media_type=item.content_type,
        headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/experiments/{experiment_id}/attachments/{attachment_id}")
def delete_experiment_attachment(
    experiment_id: int, attachment_id: int, db: Session = Depends(get_db)
):
    item = (
        db.query(ExperimentAttachment)
        .filter_by(id=attachment_id, experiment_id=experiment_id)
        .first()
    )
    if not item:
        raise HTTPException(404, "Experiment image not found")
    path = (ROOT / item.stored_path).resolve()
    if ATTACHMENTS_ROOT.resolve() in path.parents and path.is_file():
        path.unlink()
    db.delete(item)
    db.commit()
    return {"deleted": attachment_id}


@router.put("/experiments/{experiment_id}")
def update_experiment(
    experiment_id: int, payload: ExperimentIn, db: Session = Depends(get_db)
):
    e = exp_query(db).filter_by(id=experiment_id).first()
    if not e:
        raise HTTPException(404, "Experiment not found")

    # 실행 ID와 연결된 원본 기록은 그대로 둔다. 이 API는 실험 설명 필드만
    # 수정하며, 공정/측정 배열을 보내도 기존 하위 기록을 지우거나 교체하지 않는다.
    if payload.code is not None and payload.code != e.code:
        raise HTTPException(409, "Experiment code is immutable; create a new run")
    for field in ("topic_id", "method_version_id", "demo"):
        if field in payload.model_fields_set and getattr(payload, field) != getattr(
            e, field
        ):
            raise HTTPException(
                409,
                f"Experiment {field} is immutable because it defines record provenance",
            )

    protected_records = {
        "steps": e.steps,
        "materials": e.materials,
        "results": e.results,
        "observations": e.observations,
        "environment_records": e.environment_records,
    }
    for field, records in protected_records.items():
        if field not in payload.model_fields_set:
            continue
        if records:
            raise HTTPException(
                409,
                f"Existing {field} cannot be replaced or cleared through metadata update; record a correction in a new run or process version",
            )
        if getattr(payload, field):
            raise HTTPException(
                409,
                f"Add {field} when creating a run; this endpoint only updates metadata",
            )

    for field in (
        "name",
        "target",
        "date",
        "duration_minutes",
        "operator",
        "notes",
        "status",
    ):
        if field in payload.model_fields_set:
            setattr(e, field, getattr(payload, field))
    db.commit()
    return serialize_exp(exp_query(db).filter_by(id=e.id).first())


@router.delete("/experiments/{experiment_id}")
def delete_experiment(experiment_id: int, db: Session = Depends(get_db)):
    e = db.get(Experiment, experiment_id)
    if not e:
        raise HTTPException(404, "Experiment not found")
    db.delete(e)
    db.commit()
    return {"deleted": experiment_id}


@router.get("/experiments/{experiment_id}/compare/{other_id}")
def compare_experiments(
    experiment_id: int,
    other_id: int,
    comparison_mode: str = Query(
        "same_version", pattern="^(same_version|cross_version)$"
    ),
    db: Session = Depends(get_db),
):
    a = exp_query(db).filter_by(id=experiment_id).first()
    b = exp_query(db).filter_by(id=other_id).first()
    if not a or not b:
        raise HTTPException(404, "Experiment not found")
    if a.topic_id != b.topic_id:
        raise HTTPException(
            422, "Experiments from different research topics cannot be compared"
        )
    result = compare(a, b, comparison_mode=comparison_mode)
    if result["comparison_context"]["comparison_status"] != "comparable":
        raise HTTPException(
            422,
            {
                "message": "These records cannot be compared in the selected mode.",
                "comparison_context": result["comparison_context"],
            },
        )
    result["record_kinds"] = {
        "experiment_a": "synthetic_demo" if a.demo else "lab_record",
        "experiment_b": "synthetic_demo" if b.demo else "lab_record",
    }
    if a.demo != b.demo:
        raise HTTPException(
            422, "Synthetic demo data cannot be compared with lab records"
        )
    return {"experiment_a": a.code, "experiment_b": b.code, **result}


@router.get("/experiments/{experiment_id}/failure-analysis")
def failure_analysis(
    experiment_id: int,
    comparison_mode: str = Query(
        "same_version", pattern="^(same_version|cross_version)$"
    ),
    db: Session = Depends(get_db),
):
    e = exp_query(db).filter_by(id=experiment_id).first()
    if not e:
        raise HTTPException(404, "Experiment not found")
    pool = exp_query(db).filter(Experiment.topic_id == e.topic_id).all()
    return analyze(e, pool, comparison_mode=comparison_mode)


@router.post("/demo/seed")
def seed(topic_id: int, db: Session = Depends(get_db)):
    if not db.get(ResearchTopic, topic_id):
        raise HTTPException(404, "Research topic not found")
    return {"seeded": seed_demo(db, topic_id), "label": "DEMO DATA"}
