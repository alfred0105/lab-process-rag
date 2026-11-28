"""Gemma 질문과 시뮬레이션 입력 설명 API.

이 모듈은 모델 설명과 대화 이력 저장 경계를 담당합니다. 저장된 입력의
존재 여부와 수치 준비도는 결정론적 검사 결과만 사용합니다.
"""

import json

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.experiment_serialization import (
    experiment_query as exp_query,
    experiment_record_text,
    serialize_experiment as serialize_exp,
)
from app.api.paper_routes import retrieval
from app.db.database import get_db
from app.db.models import AssistantInteraction, Experiment, ExperimentMethod, ResearchTopic
from app.schemas.core import AssistantAsk, Claim, EvidenceStatus, SimulationInputReviewRequest
from app.services.llm import (
    AISettings,
    LLMUnavailable,
    configured_provider,
    inference_semaphore,
)
from app.services.simulation.readiness import assess_simulation_inputs

router = APIRouter()


# 선택된 연구 주제·방법·공정 단계만 대화 컨텍스트에 포함합니다.
def gemma_context_text(db, scope, topic_id, selected, step_name=None):
    """Gemma에 필요한 실험 맥락만 구성하며 인용은 논문 근거에 한정합니다."""
    if scope == "topic":
        if topic_id is None:
            return None, {"scope": scope, "label": None}
        topic = db.get(ResearchTopic, topic_id)
        if not topic:
            raise HTTPException(404, "Research topic not found")
        lines = [f"RESEARCH TOPIC: {topic.name}"]
        if topic.description:
            lines.append(f"Description: {topic.description}")
        lines.append("METHODS AND LATEST DEFINED CONDITIONS")
        methods = (
            db.query(ExperimentMethod)
            .filter_by(topic_id=topic.id)
            .order_by(ExperimentMethod.name)
            .all()
        )
        for method in methods:
            version = max(
                method.versions, key=lambda item: item.version_number, default=None
            )
            lines.append(f"- Method: {method.name} — {method.description}")
            if version:
                for step in version.process_map:
                    lines.append(
                        f"  Step: {step.get('name', '')} — {step.get('description', '')}"
                    )
                for condition in version.condition_definitions:
                    lines.append(
                        f"  Condition: {condition.get('step_name', '')}.{condition.get('name', '')} ({condition.get('unit', '')})"
                    )
                for material in version.material_definitions:
                    lines.append(
                        f"  Required material: {material.get('name', '')} ({material.get('unit', '')})"
                    )
        lines.append("RECENT EXECUTION RECORDS (latest 8; recorded values only)")
        recent = (
            exp_query(db)
            .filter(Experiment.topic_id == topic.id)
            .order_by(Experiment.id.desc())
            .limit(8)
            .all()
        )
        for item in recent:
            record = serialize_exp(item)
            variables = [
                f"{step['name']}.{value['name']}={value['value']} {value.get('unit') or ''}".strip()
                for step in record["steps"]
                for value in step["variables"]
            ]
            result_values = [
                f"{value['key']}={value['value']} {value.get('unit') or ''}".strip()
                for value in record["results"]
            ]
            lines.append(
                f"- {record['code']} · {record['name']} · {record['status']} · {record['target']}"
            )
            lines.append(
                f"  Recorded conditions: {'; '.join(variables[:20]) if variables else 'none'}"
            )
            if result_values:
                lines.append(f"  Results: {'; '.join(result_values[:8])}")
            if record.get("stage_experiments"):
                for partial in record["stage_experiments"][:20]:
                    partial_values = [
                        f"{value.get('name', '')}={value.get('value', '')} {value.get('unit') or ''}".strip()
                        for value in partial.get("conditions", [])
                        + partial.get("results", [])
                    ]
                    lines.append(
                        f"  Partial experiment · {partial['step_name']} · {partial['name']} · {partial.get('status', 'recorded')}: {'; '.join(partial_values) or 'no values recorded'}"
                    )
        record_ids = [item.id for item in recent]
        if selected and selected.id not in record_ids:
            lines.extend(
                [
                    "USER-SELECTED EXECUTION RECORD",
                    experiment_record_text(serialize_exp(selected)),
                ]
            )
            record_ids.append(selected.id)
        return "\n".join(lines), {
            "scope": scope,
            "label": topic.name,
            "records_included": len(record_ids),
            "experiment_ids": record_ids,
        }

    if selected is None:
        raise HTTPException(
            422, "Select an experiment record for method or step context"
        )
    if not selected.method_version:
        raise HTTPException(
            422, "The selected experiment has no reusable method version"
        )
    version = selected.method_version
    method = version.method
    record = serialize_exp(selected)
    if scope == "method":
        lines = [
            f"REUSABLE METHOD: {method.name} v{version.version_label}",
            f"Description: {method.description}",
            "PROCESS STEPS",
        ]
        for step in version.process_map:
            lines.append(f"- {step.get('name', '')}: {step.get('description', '')}")
        lines.append("DEFINED CONDITIONS")
        for condition in version.condition_definitions:
            lines.append(
                f"- {condition.get('step_name', '')}.{condition.get('name', '')} = {condition.get('unit', '')} (definition only; execution values are in the selected run)"
            )
        lines.append("REQUIRED MATERIALS")
        lines.extend(
            f"- {item.get('name', '')} ({item.get('unit', '')})"
            for item in version.material_definitions
        )
        lines.extend(["SELECTED EXECUTION RECORD", experiment_record_text(record)])
        return "\n".join(lines), {
            "scope": scope,
            "label": f"{method.name} v{version.version_label}",
            "experiment_id": selected.id,
        }

    if scope == "step":
        if not step_name:
            raise HTTPException(422, "Select a process step for step context")
        step = next(
            (item for item in record["steps"] if item["name"] == step_name), None
        )
        if not step:
            raise HTTPException(
                422, "The selected process step is not in this experiment"
            )
        conditions = [
            item
            for item in version.condition_definitions
            if item.get("step_name") == step_name
        ]
        lines = [
            f"PROCESS STEP: {method.name} v{version.version_label} · {step_name}",
            f"Execution: {record['code']} · {record['name']} · {record['status']}",
        ]
        if step.get("description"):
            lines.append(f"Description: {step['description']}")
        lines.append("DEFINED CONDITIONS")
        lines.extend(
            f"- {item.get('name', '')} ({item.get('unit', '')})" for item in conditions
        )
        lines.append("RECORDED VALUES")
        lines.extend(
            f"- {item['name']}: {item['value']} {item.get('unit') or ''}".strip()
            for item in step["variables"]
        )
        lines.append("ENVIRONMENT MEASUREMENTS")
        env = [
            item
            for item in record.get("environment_records", [])
            if item["step_name"] == step_name
        ]
        lines.extend(
            f"- {item['phase']}: temperature {item.get('temperature_c')} °C; relative humidity {item.get('relative_humidity_percent')} %RH; pressure {item.get('pressure_kpa')} kPa; notes: {item.get('notes', '')}"
            for item in env
        )
        if not env:
            lines.append("- No environment measurements recorded for this step.")
        return "\n".join(lines), {
            "scope": scope,
            "label": f"{method.name} · {step_name}",
            "experiment_id": selected.id,
            "step_name": step_name,
        }
    raise HTTPException(422, "Unknown Gemma context scope")


# 모델 상태 조회는 연결 여부만 보고하며 과학 결과를 평가하지 않습니다.
@router.get("/ai/status")
def ai_status():
    settings = AISettings.from_environment()
    status = {
        "provider": settings.provider,
        "model": settings.ollama_model or None if settings.enabled else None,
        "enabled": settings.enabled,
        "reachable": False,
        "model_installed": False,
        "memory_profile": settings.memory_profile,
    }
    if not settings.enabled:
        return status
    try:
        response = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=2.0)
        response.raise_for_status()
        available = response.json().get("models", [])
        names = {item.get("name") or item.get("model") for item in available}
        status["reachable"] = True
        status["model_installed"] = settings.ollama_model in names
    except (httpx.HTTPError, ValueError, TypeError):
        pass
    return status


# 인용과 실험 참조는 요청에 제공된 ID 집합 안에서만 허용합니다.
@router.post("/assistant/ask")
def assistant_ask(payload: AssistantAsk, db: Session = Depends(get_db)):
    settings = AISettings.from_environment()
    try:
        provider = configured_provider(settings)
    except ValueError as exc:
        raise HTTPException(503, str(exc))
    if provider is None:
        raise HTTPException(
            503, "Local AI is disabled. Set AI_PROVIDER=ollama to enable it."
        )

    topic_id = payload.topic_id
    experiment_context = None
    selected = None
    if payload.experiment_id is not None:
        selected = exp_query(db).filter_by(id=payload.experiment_id).first()
        if not selected:
            raise HTTPException(404, "Experiment not found")
        if topic_id is not None and selected.topic_id != topic_id:
            raise HTTPException(
                422, "Selected experiment belongs to another research topic"
            )
        topic_id = selected.topic_id
        experiment_context = serialize_exp(selected)
    experiment_context_text, scope_info = gemma_context_text(
        db, payload.context_scope, topic_id, selected, payload.context_step_name
    )
    evidence = retrieval.search(
        db, payload.query, settings.evidence_limit, topic_id=topic_id
    )
    if (
        not evidence
        and not payload.allow_general_knowledge
        and not experiment_context_text
    ):
        response = {
            "claims": [
                {
                    "claim": "No matching paper excerpts or selected lab context were found. Turn on Gemma general knowledge, choose a context scope, or add a paper.",
                    "status": EvidenceStatus.UNKNOWN.value,
                    "evidence_ids": [],
                    "experiment_refs": [],
                }
            ],
            "evidence": [],
            "evidence_gaps": [],
            "model": settings.ollama_model,
            "experiment_context": None,
            "context_scope": scope_info,
            "research_trace": {
                "summary_index_scanned": True,
                "summary_matches": [],
                "source_passages_read": 0,
                "experiment_record_loaded": False,
                "context_scope": scope_info,
            },
        }
        return save_assistant_interaction(
            db,
            payload,
            topic_id,
            selected.id if selected else None,
            settings.ollama_model,
            scope_info,
            response,
        )

    semaphore = inference_semaphore()
    if not semaphore.acquire(timeout=2.0):
        raise HTTPException(
            503,
            "The local model is busy. Please retry shortly.",
            headers={"Retry-After": "2"},
        )
    try:
        language_instruction = (
            (
                "Answer in natural, idiomatic Korean as a Korean-speaking researcher would explain it to a colleague. Avoid literal translation and awkward English word order; use familiar Korean lab terminology, while preserving standard instrument abbreviations, material formulas, units, and citation identifiers."
            )
            if payload.language == "ko"
            else "Answer in natural English."
        )
        result = provider.generate(
            f"{language_instruction}\n\nUser question: {payload.query}",
            evidence,
            payload.allow_general_knowledge,
            experiment_context_text,
        )
    except LLMUnavailable as exc:
        raise HTTPException(502, str(exc))
    finally:
        semaphore.release()

    allowed_ids = {item["evidence_id"] for item in evidence}
    try:
        claims = [Claim.model_validate(item) for item in result["claims"]]
    except Exception as exc:
        raise HTTPException(
            502,
            "The local model returned claims that failed evidence schema validation.",
        ) from exc
    selected_refs = set(scope_info.get("experiment_ids", []))
    if scope_info.get("experiment_id") is not None:
        selected_refs.add(scope_info["experiment_id"])
    if any(not set(claim.experiment_refs).issubset(selected_refs) for claim in claims):
        raise HTTPException(
            502,
            "The local model referenced an experiment record that was not supplied.",
        )
    if not claims:
        claims = [
            Claim(
                claim="The model did not return a supported claim.",
                status=EvidenceStatus.UNKNOWN,
                evidence_ids=[],
            )
        ]
    for claim in claims:
        if (
            claim.status == EvidenceStatus.MODEL_KNOWLEDGE
            and not payload.allow_general_knowledge
        ):
            raise HTTPException(
                502,
                "The model used general knowledge even though that option was turned off.",
            )
        if not set(claim.evidence_ids).issubset(allowed_ids):
            raise HTTPException(
                502,
                "The local model cited an evidence ID that was not included in its prompt.",
            )
    gaps = []
    gap_values = result.get("evidence_gaps", [])
    for item in gap_values[:5] if isinstance(gap_values, list) else []:
        if not isinstance(item, dict):
            continue
        need = str(item.get("need", "")).strip()[:300]
        why = str(item.get("why_needed", "")).strip()[:400]
        query_values = item.get("search_queries", [])
        queries = (
            [
                str(value).strip()[:180]
                for value in query_values[:3]
                if str(value).strip()
            ]
            if isinstance(query_values, list)
            else []
        )
        if need and why:
            gaps.append({"need": need, "why_needed": why, "search_queries": queries})
    if not evidence and payload.allow_general_knowledge and not gaps:
        gaps = [
            {
                "need": "A paper source directly addressing this question",
                "why_needed": "Gemma answered from general knowledge because no matching paper excerpts are indexed yet. Add a relevant paper to verify the answer against published work.",
                "search_queries": [payload.query[:180]],
            }
        ]
    response = {
        "claims": [claim.model_dump(mode="json") for claim in claims],
        "evidence": evidence,
        "evidence_gaps": gaps,
        "model": settings.ollama_model,
        "experiment_context": {
            "id": experiment_context["id"],
            "code": experiment_context["code"],
            "name": experiment_context["name"],
            "method_name": experiment_context.get("method_name"),
            "method_version": experiment_context.get("method_version"),
            "method_run_number": experiment_context.get("method_run_number"),
        }
        if experiment_context
        else None,
        "context_scope": scope_info,
        "research_trace": {
            "summary_index_scanned": True,
            "summary_matches": list(
                dict.fromkeys(
                    item["paper_title"]
                    for item in evidence
                    if item.get("retrieved_via") == "paper summary"
                )
            ),
            "source_passages_read": len(evidence),
            "experiment_record_loaded": experiment_context is not None,
            "context_scope": scope_info,
        },
    }
    return save_assistant_interaction(
        db,
        payload,
        topic_id,
        selected.id if selected else None,
        settings.ollama_model,
        scope_info,
        response,
    )


def save_assistant_interaction(
    db: Session,
    payload: AssistantAsk,
    topic_id: int | None,
    experiment_id: int | None,
    model: str | None,
    scope_info: dict,
    response: dict,
):
    row = AssistantInteraction(
        topic_id=topic_id,
        experiment_id=experiment_id,
        query=payload.query,
        allow_general_knowledge=payload.allow_general_knowledge,
        context_scope=scope_info.get("scope", "topic"),
        context_label=scope_info.get("label") or "",
        model=model or "",
        response_json=response,
    )
    db.add(row)
    db.flush()
    response["history_id"] = row.id
    row.response_json = response
    db.commit()
    db.refresh(row)
    return response


# 대화 응답과 사용한 컨텍스트 범위를 기록 이력으로 제공합니다.
@router.get("/assistant/history")
def assistant_history(
    topic_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
):
    query = db.query(AssistantInteraction)
    if topic_id is not None:
        query = query.filter(AssistantInteraction.topic_id == topic_id)
    rows = (
        query.order_by(
            AssistantInteraction.created_at.desc(), AssistantInteraction.id.desc()
        )
        .limit(limit)
        .all()
    )
    return [
        {
            "id": row.id,
            "topic_id": row.topic_id,
            "experiment_id": row.experiment_id,
            "query": row.query,
            "allow_general_knowledge": row.allow_general_knowledge,
            "context_scope": row.context_scope,
            "context_label": row.context_label,
            "model": row.model,
            "created_at": row.created_at.isoformat() + "Z",
            "response": row.response_json,
        }
        for row in rows
    ]


# 입력 누락은 결정론적으로 판정하고, Gemma는 필요성 설명만 보탭니다.
@router.post("/simulations/input-review")
def simulation_input_review(
    payload: SimulationInputReviewRequest, db: Session = Depends(get_db)
):
    experiment = exp_query(db).filter_by(id=payload.experiment_id).first()
    if not experiment:
        raise HTTPException(404, "Experiment not found")
    if experiment.demo:
        raise HTTPException(422, "Simulation input review uses non-demo records only")
    settings = AISettings.from_environment()
    try:
        provider = configured_provider(settings)
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from exc
    if provider is None:
        raise HTTPException(
            503,
            "Local AI is disabled. Enable the local model to review simulation inputs.",
        )

    record = serialize_exp(experiment)
    readiness = assess_simulation_inputs(record)
    compact = [
        {
            "group": group["key"],
            "conditional": group["conditional"],
            "checks": [
                [
                    check["key"],
                    check["present"],
                    check["required"],
                    check.get("reason"),
                    check.get("recorded_value"),
                    check.get("recorded_unit"),
                ]
                for check in group["checks"]
            ],
        }
        for group in readiness["groups"]
    ]
    if payload.language == "ko":
        prompt = (
            f"저장 기록 점검표(JSON): {json.dumps(compact, ensure_ascii=False, separators=(',', ':'))}. "
            "점검표가 기록 유무의 기준입니다. 여기의 상태를 다시 판단하거나 다르게 말하지 마세요. "
            "PHREEQC는 수용액 평형 계산을 선택할 때만 해당하며 OpenFOAM 혼합은 교반 액체를 모델링할 때만 해당합니다. "
            "점검표에 나온 누락 입력이 왜 필요한지 짧게 설명하고, 조건부 계산을 원하는지 물어보세요. "
            "값이 필요하면 아는 경우 공정 기록에 입력하고 모르면 공란으로 두라고 안내하세요. "
            "순도, 원액 농도, 수화물, 로트, 용기 치수, 유체 물성을 추측하지 마세요. "
            "저장 기록의 사실을 주장하지 말고, 논문 근거를 받지 않았으므로 모든 설명은 MODEL_KNOWLEDGE로 표시하세요. "
            "응답은 지정된 JSON 형식만 사용하고, 실험 ID나 evidence ID를 만들지 마세요."
        )
        context_label = "시뮬레이션 입력 점검"
    else:
        prompt = (
            f"Saved-record check (JSON): {json.dumps(compact, separators=(',', ':'))}. "
            "This report is authoritative for presence/absence; do not re-evaluate or contradict it. "
            "PHREEQC applies only when aqueous equilibrium is selected; OpenFOAM mixer inputs apply only for a stirred-liquid model. "
            "Briefly explain why the reported missing inputs matter and ask whether the conditional calculation is wanted. "
            "Ask the user to enter known values in the process record or leave unknown values blank. Never guess purity, stock concentration, hydrate, lot, geometry, or fluid properties. "
            "Do not make claims about recorded facts. No paper excerpts are supplied, so label explanations MODEL_KNOWLEDGE. "
            "Return only the required JSON format and do not create experiment or evidence IDs."
        )
        context_label = "Simulation input review"

    semaphore = inference_semaphore()
    if not semaphore.acquire(timeout=2.0):
        raise HTTPException(
            503,
            "The local model is busy. Please retry shortly.",
            headers={"Retry-After": "2"},
        )
    try:
        result = provider.generate(prompt, [], True, experiment_record_text(record))
    except LLMUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    finally:
        semaphore.release()

    # This route deliberately exposes Gemma explanations as model knowledge;
    # saved-field presence comes only from the deterministic readiness report.
    field_terms = {
        "pH": ["pH"],
        "temperature": ["temperature", "온도"],
        "dissolved_total": ["dissolved_total", "용존 원소 총량"],
        "material_identity": ["material_identity", "재료 식별"],
        "material_amounts": ["material_amounts", "투입량"],
        "lot_and_supplier": ["lot_and_supplier", "로트", "공급처"],
        "liquid_volume": ["liquid_volume", "용액 부피"],
        "vessel_geometry": ["vessel_geometry", "용기 형상", "용기 치수"],
        "impeller_geometry": ["impeller_geometry", "임펠러"],
        "stirring_speed": ["stirring_speed", "교반 속도"],
        "fluid_density": ["fluid_density", "유체 밀도"],
        "fluid_viscosity": ["fluid_viscosity", "유체 점도"],
    }
    negative_terms = (
        "누락",
        "기록되지",
        "입력되지",
        "없음",
        "없는",
        "빠졌",
        "missing",
        "not recorded",
        "not present",
        "absent",
    )
    positive_terms = (
        "기록되었",
        "입력되었",
        "기록되어",
        "입력되어",
        "확인되었",
        "있음",
        "있는",
        "present",
        "recorded",
        "found",
    )

    def contradicts_readiness(statement: str) -> bool:
        lowered = statement.lower()
        for group in readiness["groups"]:
            for check in group["checks"]:
                aliases = field_terms.get(check["key"], [check["key"]])
                if not any(alias.lower() in lowered for alias in aliases):
                    continue
                if check["present"] and any(term in lowered for term in negative_terms):
                    return True
                if not check["present"] and any(
                    term in lowered for term in positive_terms
                ):
                    return True
        return False

    claims = []
    for item in result.get("claims", [])[:8]:
        if not isinstance(item, dict):
            continue
        statement = str(item.get("claim", "")).strip()[:1600]
        if statement and not contradicts_readiness(statement):
            claims.append(
                {
                    "claim": statement,
                    "status": EvidenceStatus.MODEL_KNOWLEDGE.value,
                    "evidence_ids": [],
                    "experiment_refs": [],
                }
            )
    if not claims:
        claims = [
            {
                "claim": "Gemma did not return an explanation. Use the saved input check above; no values were changed.",
                "status": EvidenceStatus.UNKNOWN.value,
                "evidence_ids": [],
                "experiment_refs": [],
            }
        ]
    gaps = []
    for item in (
        result.get("evidence_gaps", [])[:5]
        if isinstance(result.get("evidence_gaps", []), list)
        else []
    ):
        if not isinstance(item, dict):
            continue
        need = str(item.get("need", "")).strip()[:300]
        why = str(item.get("why_needed", "")).strip()[:400]
        queries = item.get("search_queries", [])
        if need and why:
            if contradicts_readiness(need + " " + why):
                continue
            gaps.append(
                {
                    "need": need,
                    "why_needed": why,
                    "search_queries": [
                        str(value).strip()[:180]
                        for value in queries[:3]
                        if str(value).strip()
                    ]
                    if isinstance(queries, list)
                    else [],
                }
            )
    scope_info = {
        "scope": "method",
        "label": context_label,
        "experiment_id": experiment.id,
    }
    history_payload = AssistantAsk(
        query="시뮬레이션 입력 누락 검토",
        allow_general_knowledge=True,
        experiment_id=experiment.id,
        topic_id=experiment.topic_id,
        context_scope="method",
        language=payload.language,
    )
    response = {
        "claims": claims,
        "evidence": [],
        "evidence_gaps": gaps,
        "model": settings.ollama_model,
        "experiment_context": {
            "id": experiment.id,
            "code": experiment.code,
            "name": experiment.name,
            "method_name": record.get("method_name"),
            "method_version": record.get("method_version"),
            "method_run_number": record.get("method_run_number"),
        },
        "context_scope": scope_info,
        "research_trace": {
            "summary_index_scanned": False,
            "summary_matches": [],
            "source_passages_read": 0,
            "experiment_record_loaded": True,
            "context_scope": scope_info,
        },
    }
    return save_assistant_interaction(
        db,
        history_payload,
        experiment.topic_id,
        experiment.id,
        settings.ollama_model,
        scope_info,
        response,
    )
