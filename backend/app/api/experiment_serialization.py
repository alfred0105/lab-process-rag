"""실험 조회와 응답 변환을 한곳에서 관리합니다.

원본 실험 레코드는 수정하지 않고, 화면과 Gemma 컨텍스트에서 필요한
표현만 만들어냅니다.
"""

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


def experiment_record_text(record):
    """화면용 공정 기록을 모델에 전달할 간결한 순서형 텍스트로 바꿉니다."""
    lines = [
        f"EXPERIMENT {record['code']} (record id {record['id']})",
        f"Name: {record['name']}",
        f"Target: {record['target']}",
        f"Status: {record['status']}",
    ]
    if record.get("method_name"):
        version = (
            f" v{record['method_version']}" if record.get("method_version") else ""
        )
        run_number = (
            f" · run {record['method_run_number']}"
            if record.get("method_run_number")
            else ""
        )
        lines.append(f"Reusable method: {record['method_name']}{version}{run_number}")
    if record.get("date"):
        lines.append(f"Date: {record['date']}")
    if record.get("operator"):
        lines.append(f"Operator: {record['operator']}")
    if record.get("notes"):
        lines.append(f"Notes: {record['notes']}")
    lines.append("MATERIALS USED")
    if record.get("materials"):
        for item in record["materials"]:
            amount = f"{item.get('amount') or ''} {item.get('unit') or ''}".strip()
            details = [f"amount: {amount}" if amount else "amount not recorded"]
            if item.get("role"):
                details.append(f"role: {item['role']}")
            if item.get("lot_number"):
                details.append(f"lot: {item['lot_number']}")
            if item.get("supplier"):
                details.append(f"supplier: {item['supplier']}")
            lines.append(f"- {item['name']} ({'; '.join(details)})")
    else:
        lines.append("No materials have been recorded.")
    lines.append("PROCESS MAP (follow the numbered order)")
    if record.get("steps"):
        for index, step in enumerate(record["steps"], 1):
            lines.append(
                f"{index}. {step['name']} ({step.get('step_type', 'process')})"
            )
            if step.get("description"):
                lines.append(f"   Action: {step['description']}")
            for variable in step.get("variables", []):
                value = f"{variable['value']} {variable.get('unit') or ''}".strip()
                material = (
                    f"; material: {variable['material']}"
                    if variable.get("material")
                    else ""
                )
                lines.append(f"   - {variable['name']}: {value}{material}")
    else:
        lines.append("No process steps have been recorded.")
    if record.get("stage_experiments"):
        lines.append("PARTIAL EXPERIMENTS WITHIN PROCESS STAGES")
        for item in record["stage_experiments"]:
            lines.append(
                f"- {item['step_name']} · {item['name']} · {item.get('performed_at', '')} · {item.get('status', 'recorded')}"
            )
            for value in item.get("conditions", []):
                lines.append(
                    f"  Condition: {value.get('name', '')} = {value.get('value', '')} {value.get('unit') or ''}".rstrip()
                )
            for value in item.get("results", []):
                lines.append(
                    f"  Result: {value.get('name', '')} = {value.get('value', '')} {value.get('unit') or ''}".rstrip()
                )
            if item.get("notes"):
                lines.append(f"  Notes: {item['notes']}")
    if record.get("step_logs"):
        lines.append("STEP MEASUREMENTS AND OBSERVATIONS")
        for item in record["step_logs"]:
            lines.append(
                f"- {item['step_name']} · {item.get('kind', 'measurement')} · {item.get('label', '')}: {item.get('value', '')} {item.get('unit') or ''} · {item.get('notes', '')}"
            )
    lines.append("RECORDED RESULTS")
    lines.extend(
        f"- {item['key']}: {item['value']} {item.get('unit') or ''}".strip()
        for item in record.get("results", [])
    )
    if not record.get("results"):
        lines.append("No results have been recorded.")
    lines.append("OBSERVATIONS")
    lines.extend(
        f"- {item.get('category', 'observation')}: {item['description']}"
        for item in record.get("observations", [])
    )
    if not record.get("observations"):
        lines.append("No observations have been recorded.")
    return "\n".join(lines)
