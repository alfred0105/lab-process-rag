"""Shared experiment queries and API representations."""

from sqlalchemy.orm import Session, selectinload

from app.db.models import (
    Experiment,
    ExperimentAttachment,
    ExperimentEnvironmentRecord,
    ProcessStageExperiment,
    ProcessStep,
    ProcessStepLog,
)


def experiment_query(db: Session):
    return db.query(Experiment).options(
        selectinload(Experiment.steps).selectinload(ProcessStep.variables),
        selectinload(Experiment.materials),
        selectinload(Experiment.results),
        selectinload(Experiment.observations),
        selectinload(Experiment.environment_records).selectinload(
            ExperimentEnvironmentRecord.step
        ),
        selectinload(Experiment.step_logs).selectinload(ProcessStepLog.step),
        selectinload(Experiment.attachments).selectinload(ExperimentAttachment.step),
        selectinload(Experiment.stage_experiments).selectinload(
            ProcessStageExperiment.step
        ),
    )


def serialize_experiment(experiment: Experiment) -> dict:
    method = experiment.method_version.method if experiment.method_version else None
    return {
        "id": experiment.id,
        "code": experiment.code,
        "name": experiment.name,
        "target": experiment.target,
        "date": experiment.date,
        "duration_minutes": experiment.duration_minutes,
        "operator": experiment.operator,
        "notes": experiment.notes,
        "status": experiment.status,
        "demo": experiment.demo,
        "topic_id": experiment.topic_id,
        "method_version_id": experiment.method_version_id,
        "method_name": method.name if method else None,
        "method_version": experiment.method_version.version_number
        if experiment.method_version
        else None,
        "method_version_label": experiment.method_version.version_label
        if experiment.method_version
        else None,
        "method_run_number": experiment.method_run_number,
        "steps": [
            {
                "id": step.id,
                "name": step.name,
                "step_type": step.step_type,
                "order_index": step.order_index,
                "description": step.description,
                "variables": [
                    {
                        "id": variable.id,
                        "name": variable.name,
                        "value": variable.value,
                        "unit": variable.unit,
                        "material": variable.material,
                        "source_type": variable.source_type,
                        "source_id": variable.source_id,
                    }
                    for variable in step.variables
                ],
            }
            for step in experiment.steps
        ],
        "materials": [
            {
                "id": material.id,
                "name": material.name,
                "amount": material.amount,
                "unit": material.unit,
                "role": material.role,
                "lot_number": material.lot_number,
                "supplier": material.supplier,
                "source_material_id": material.source_material_id,
                "source_topic_id": material.source_material.topic_id
                if material.source_material
                else None,
                "source_topic_name": material.source_material.topic.name
                if material.source_material and material.source_material.topic
                else None,
            }
            for material in experiment.materials
        ],
        "results": [
            {"key": result.key, "value": result.value, "unit": result.unit}
            for result in experiment.results
        ],
        "observations": [
            {
                "category": item.category,
                "description": item.description,
                "severity": item.severity,
            }
            for item in experiment.observations
        ],
        "environment_records": [
            {
                "id": item.id,
                "step_id": item.process_step_id,
                "step_name": item.step.name,
                "phase": item.phase,
                "temperature_c": item.temperature_c,
                "relative_humidity_percent": item.relative_humidity_percent,
                "pressure_kpa": item.pressure_kpa,
                "notes": item.notes,
                "measured_at": item.measured_at.isoformat() + "Z",
            }
            for item in experiment.environment_records
        ],
        "step_logs": [
            {
                "id": item.id,
                "step_id": item.process_step_id,
                "step_name": item.step.name,
                "kind": item.kind,
                "label": item.label,
                "value": item.value,
                "unit": item.unit,
                "notes": item.notes,
                "occurred_at": item.occurred_at.isoformat() + "Z",
            }
            for item in experiment.step_logs
        ],
        "stage_experiments": [
            {
                "id": item.id,
                "experiment_id": item.experiment_id,
                "step_id": item.process_step_id,
                "step_name": item.step.name,
                "name": item.name,
                "performed_at": item.performed_at.isoformat() + "Z",
                "status": item.status,
                "conditions": item.conditions or [],
                "results": item.results or [],
                "notes": item.notes,
            }
            for item in experiment.stage_experiments
        ],
        "attachments": [
            {
                "id": item.id,
                "step_id": item.process_step_id,
                "step_name": item.step.name,
                "filename": item.filename,
                "content_type": item.content_type,
                "caption": item.caption,
                "image_url": f"/api/experiments/attachments/{item.id}/image",
                "created_at": item.created_at.isoformat() + "Z",
            }
            for item in experiment.attachments
        ],
    }
