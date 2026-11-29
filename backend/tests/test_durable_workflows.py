import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import worker
from app.db.database import Base
from app.db.models import (
    Experiment,
    ProcessStep,
    ProcessVariable,
    ResearchTopic,
    SimulationRun,
    WorkflowNode,
    WorkflowRun,
)
from app.db.time import utc_now_naive
from app.schemas.core import WorkflowCreateRequest


def _db(tmp_path, monkeypatch):
    engine=create_engine(f"sqlite:///{tmp_path/'worker.db'}",connect_args={"check_same_thread":False,"timeout":20})
    sessions=sessionmaker(bind=engine,autoflush=False,autocommit=False)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(worker,"SessionLocal",sessions)
    db=sessions();topic=ResearchTopic(name="workflow",description="")
    db.add(topic);db.flush()
    experiment=Experiment(code="WF-001",name="workflow test",target="validation",status="planned",topic_id=topic.id,demo=False)
    db.add(experiment);db.flush()
    db.commit()
    return engine,sessions,db,topic,experiment


def test_workflow_request_rejects_cycles_and_untyped_handoffs():
    with pytest.raises(ValidationError):
        WorkflowCreateRequest(topic_id=1,experiment_id=1,goal="cycle graph",nodes=[
            {"key":"a","tool_id":"experiment.data_quality.v1","depends_on":["b"]},
            {"key":"b","tool_id":"experiment.data_quality.v1","depends_on":["a"]}])


def test_two_workers_cannot_claim_same_workflow_node(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="claim contention",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush();db.add(WorkflowNode(workflow_id=flow.id,node_key="quality",tool_id="experiment.data_quality.v1",dependency_keys=[],input_json={},created_at=utc_now_naive()))
    db.commit();db.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims=list(pool.map(lambda name:worker._workflow_claim(name),("worker-a","worker-b")))
    claimed=[item for item in claims if item]
    assert len(claimed)==1
    assert claimed[0][2]==1
    engine.dispose()


def test_separate_worker_processes_share_one_atomic_durable_queue(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="multi process claim",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush();db.add(WorkflowNode(workflow_id=flow.id,node_key="quality",tool_id="experiment.data_quality.v1",dependency_keys=[],input_json={},created_at=utc_now_naive()))
    db.commit();db.close();engine.dispose()
    db_path=tmp_path/"worker.db";env={**os.environ,"LAB_PROCESS_DB_PATH":str(db_path)}
    backend_dir=os.path.dirname(os.path.dirname(__file__))
    processes=[subprocess.Popen([sys.executable,"-m","app.worker","--once"],cwd=backend_dir,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(2)]
    results=[process.communicate(timeout=20)+(process.returncode,) for process in processes]
    assert all(result[2] in {0,1} for result in results),results
    engine2=create_engine(f"sqlite:///{db_path}");session2=sessionmaker(bind=engine2)();node=session2.query(WorkflowNode).one()
    assert node.status=="COMPLETED"
    assert node.attempt==1
    assert node.lease_generation==1
    session2.close();engine2.dispose()


def test_durable_worker_executes_dag_and_persists_terminal_state(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="quality check",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush()
    db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="quality",tool_id="experiment.data_quality.v1",dependency_keys=[],input_json={},created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="child",tool_id="experiment.data_quality.v1",dependency_keys=["quality"],input_json={},created_at=utc_now_naive())])
    db.commit();db.close()
    assert worker.run_once("test-worker") is True
    assert worker.run_once("test-worker") is True
    db=sessions();saved=db.query(WorkflowRun).one();nodes=db.query(WorkflowNode).order_by(WorkflowNode.id).all()
    assert saved.status=="COMPLETED"
    assert [item.status for item in nodes]==["COMPLETED","COMPLETED"]
    assert [item.lease_generation for item in nodes]==[1,1]
    assert all(item.output_json is not None for item in nodes)
    db.close();engine.dispose()


def test_durable_worker_passes_simulated_wet_film_to_drying_with_verified_lineage(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="linked spin coating and drying",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush()
    spin={"substrate_length_mm":25,"substrate_width_mm":25,"dispensed_volume_ml":0.05,
        "density_kg_m3":850,"dynamic_viscosity_pa_s":0.002,"coating_cycles":2,
        "spin_program":[{"rpm":500,"duration_s":5},{"rpm":3000,"duration_s":30}]}
    dry={"wet_thickness_um":{"$ref":{"node":"spin","path":"results.end_of_spin_wet_thickness_um",
            "unit":"um","meaning":"end-of-spin wet-film thickness"}},
        "solids_volume_fraction":0.04,"solid_molar_volume_m3_mol":0.0001,
        "solvents":[{"solvent_id":"ethanol","volume_fraction":1}],"temperature_c":25,
        "mass_transfer_m_s":0.001,"duration_s":120}
    db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="spin",tool_id="coating.spin.ebp.v1",dependency_keys=[],
            input_json={"inputs":spin},created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="drying",tool_id="coating.drying.solvent.v1",dependency_keys=["spin"],
            input_json={"inputs":dry},created_at=utc_now_naive()),
    ])
    db.commit();db.close()

    assert worker.run_once("process-simulation-worker")
    assert worker.run_once("process-simulation-worker")
    db=sessions();saved_flow=db.query(WorkflowRun).one()
    spin_node=db.query(WorkflowNode).filter_by(node_key="spin").one()
    dry_node=db.query(WorkflowNode).filter_by(node_key="drying").one()
    runs=db.query(SimulationRun).order_by(SimulationRun.id).all()
    assert saved_flow.status=="COMPLETED"
    assert [spin_node.status,dry_node.status]==["COMPLETED","COMPLETED"]
    wet_um=spin_node.output_json["result"]["results"]["end_of_spin_wet_thickness_um"]
    assert dry_node.input_json["inputs"]["wet_thickness_um"]["$ref"]["path"]=="results.end_of_spin_wet_thickness_um"
    assert runs[1].input_json["wet_thickness_um"]==pytest.approx(wet_um)
    assert dry_node.output_json["handoff_provenance"][0]["source_id"]==f"simulation-run:{runs[0].id}:results.end_of_spin_wet_thickness_um"
    assert dry_node.output_json["handoff_provenance"][0]["value"]==pytest.approx(wet_um)
    assert len(runs)==2 and all(item.status=="completed" for item in runs)
    db.close();engine.dispose()


def test_failed_dependency_blocks_child_without_claiming_it(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="failure propagation",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush()
    db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="broken",tool_id="experiment.data_quality.v1",dependency_keys=[],input_json={},status="FAILED",created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="downstream",tool_id="experiment.data_quality.v1",dependency_keys=["broken"],input_json={},created_at=utc_now_naive())])
    db.commit();db.close()
    assert worker._workflow_claim("test-worker") is None
    db=sessions();node=db.query(WorkflowNode).filter_by(node_key="downstream").one()
    assert node.status=="BLOCKED" and node.error_code=="DEPENDENCY_FAILED"
    db.close();engine.dispose()


def test_typed_handoff_requires_finite_value_and_source_validation(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="typed handoff guard",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush()
    typed={"value":float("nan"),"unit":"degC","meaning":"temperature","source_type":"SIMULATION",
        "source_id":"simulation-run:1:temperature","validation_status":"NUMERICALLY_VALID","review_status":"COMPUTED"}
    db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="source",tool_id="experiment.data_quality.v1",dependency_keys=[],
            input_json={},output_json={"typed_outputs":{"temperature":typed}},status="COMPLETED",created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="consumer",tool_id="experiment.data_quality.v1",dependency_keys=["source"],
            input_json={"temperature":{"$ref":{"node":"source","path":"temperature","unit":"degC","meaning":"temperature"}}},created_at=utc_now_naive())])
    db.commit();db.close()
    assert worker.run_once("typed-handoff-worker")
    db=sessions();consumer=db.query(WorkflowNode).filter_by(node_key="consumer").one()
    assert consumer.status=="FAILED" and consumer.error_text=="typed_handoff_missing_or_incompatible"
    db.close();engine.dispose()


@pytest.mark.parametrize("override",[
    {"review_status":None},
    {"source_type":"UNTRUSTED"},
    {"source_id":""},
    {"meaning":"different physical meaning"},
    {"unit":"degC"},
])
def test_typed_handoff_rejects_missing_or_incompatible_contract_fields(tmp_path,monkeypatch,override):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="typed contract adversarial checks",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush()
    typed={"value":25.0,"unit":"pH","meaning":"calculated equilibrium pH","source_type":"LAB_RECORD",
        "source_id":"simulation-run:1:calculated_pH","validation_status":"NUMERICALLY_VALID","review_status":"COMPUTED","uncertainty":None}
    if override=={"review_status":None}:
        typed.pop("review_status")
    else:
        typed.update(override)
    db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="source",tool_id="experiment.data_quality.v1",dependency_keys=[],
            input_json={},output_json={"typed_outputs":{"calculated_pH":typed}},status="COMPLETED",created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="consumer",tool_id="experiment.data_quality.v1",dependency_keys=["source"],
            input_json={"pH":{"$ref":{"node":"source","path":"calculated_pH","unit":"pH","meaning":"calculated equilibrium pH"}}},created_at=utc_now_naive())])
    db.commit();db.close()
    assert worker.run_once("typed-contract-worker")
    db=sessions();consumer=db.query(WorkflowNode).filter_by(node_key="consumer").one()
    assert consumer.status=="FAILED" and consumer.error_text=="typed_handoff_missing_or_incompatible"
    db.close();engine.dispose()


def test_typed_phreeqc_handoff_rejects_nonexistent_persisted_source(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="reject missing persisted source",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush()
    typed={"value":8.2,"unit":"pH","meaning":"calculated equilibrium pH","source_type":"SIMULATION",
        "source_id":"simulation-run:999:calculated_pH","validation_status":"NUMERICALLY_VALID","review_status":"COMPUTED",
        "tool_id":"phreeqc.aqueous_equilibrium.v1","tool_version":"1","database_sha256":"a"*64,
        "parent_data_ids":[f"experiment:{experiment.id}"],"uncertainty":None}
    db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="source",tool_id="experiment.data_quality.v1",dependency_keys=[],
            input_json={},output_json={"typed_outputs":{"calculated_pH":typed}},status="COMPLETED",created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="consumer",tool_id="experiment.data_quality.v1",dependency_keys=["source"],
            input_json={"pH":{"$ref":{"node":"source","path":"calculated_pH","unit":"pH","meaning":"calculated equilibrium pH"}}},created_at=utc_now_naive())])
    db.commit();db.close()
    assert worker.run_once("missing-source-worker")
    db=sessions();consumer=db.query(WorkflowNode).filter_by(node_key="consumer").one()
    assert consumer.status=="FAILED" and consumer.error_text=="typed_handoff_missing_or_incompatible"
    db.close();engine.dispose()


def test_typed_handoff_propagates_verified_source_lineage(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="typed handoff lineage",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush()
    typed={"value":25.0,"unit":"degC","meaning":"temperature","source_type":"LAB_RECORD",
        "source_id":"simulation-run:1:temperature","validation_status":"NUMERICALLY_VALID","review_status":"COMPUTED","uncertainty":None}
    db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="source",tool_id="experiment.data_quality.v1",dependency_keys=[],
            input_json={},output_json={"typed_outputs":{"temperature":typed}},status="COMPLETED",created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="consumer",tool_id="experiment.data_quality.v1",dependency_keys=["source"],
            input_json={"temperature":{"$ref":{"node":"source","path":"temperature","unit":"degC","meaning":"temperature"}}},created_at=utc_now_naive())])
    db.commit();db.close()
    assert worker.run_once("typed-handoff-worker")
    db=sessions();consumer=db.query(WorkflowNode).filter_by(node_key="consumer").one()
    assert consumer.status=="COMPLETED"
    assert consumer.output_json["handoff_provenance"][0]["source_id"]=="simulation-run:1:temperature"
    assert consumer.output_json["handoff_provenance"][0]["source_type"]=="LAB_RECORD"
    db.close();engine.dispose()


def test_typed_handoff_converts_compatible_units_and_preserves_source_unit(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="unit conversion handoff",status="RUNNING",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush()
    db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="source",tool_id="experiment.data_quality.v1",dependency_keys=[],
            input_json={},output_json={"typed_outputs":{"volume":{"value":1000.0,"unit":"microliter","meaning":"measured liquid volume",
                "source_type":"LAB_RECORD","source_id":"lab-record:1:volume","validation_status":"NUMERICALLY_VALID",
                "review_status":"COMPUTED","uncertainty":10.0}}},status="COMPLETED",created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="consumer",tool_id="experiment.data_quality.v1",dependency_keys=["source"],
            input_json={"volume":{"$ref":{"node":"source","path":"volume","unit":"milliliter","meaning":"measured liquid volume"}}},created_at=utc_now_naive())])
    db.commit();db.close()
    assert worker.run_once("typed-unit-worker")
    db=sessions();consumer=db.query(WorkflowNode).filter_by(node_key="consumer").one()
    provenance=consumer.output_json["handoff_provenance"][0]
    assert consumer.status=="COMPLETED"
    assert provenance["source_unit"]=="microliter" and provenance["unit"]=="milliliter"
    assert provenance["value"]==pytest.approx(1.0)
    assert provenance["uncertainty"]==pytest.approx(0.01)
    db.close();engine.dispose()


def test_data_quality_gate_requires_review_before_dependent_tool(tmp_path,monkeypatch):
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    step=ProcessStep(experiment_id=experiment.id,name="mix",step_type="process",order_index=0,description="")
    db.add(step);db.flush();db.add(ProcessVariable(process_step_id=step.id,name="temperature",value="25",unit=None))
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="require valid inputs before analysis",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush();db.add_all([
        WorkflowNode(workflow_id=flow.id,node_key="quality",tool_id="experiment.data_quality.v1",dependency_keys=[],input_json={},created_at=utc_now_naive()),
        WorkflowNode(workflow_id=flow.id,node_key="analysis",tool_id="experiment.data_quality.v1",dependency_keys=["quality"],input_json={},created_at=utc_now_naive())])
    db.commit();db.close()
    assert worker.run_once("test-worker") is True
    assert worker._workflow_claim("test-worker") is None
    db=sessions();saved=db.query(WorkflowRun).one();nodes=db.query(WorkflowNode).order_by(WorkflowNode.id).all()
    assert saved.status=="REQUIRES_REVIEW"
    assert nodes[0].status=="REQUIRES_REVIEW" and nodes[0].output_json["issue_count"]==1
    assert nodes[1].status=="BLOCKED"
    db.close();engine.dispose()


def test_worker_execution_timeout_is_enforced():
    class LeaseStub:
        lost=type("Flag",(),{"is_set":lambda self:False})()
        cancelled=type("Flag",(),{"is_set":lambda self:False})()
        def check(self):
            if self.cancelled.is_set(): raise worker.JobCancelled("cancel")
    with pytest.raises(worker.JobTimedOut):
        worker._run_with_limits(1,LeaseStub(),lambda:__import__("time").sleep(3))

def test_worker_cancellation_interrupts_active_operation():
    import threading
    import time
    class LeaseStub:
        lost=threading.Event();cancelled=threading.Event()
        def check(self):
            if self.cancelled.is_set(): raise worker.JobCancelled("cancel")
    lease=LeaseStub();threading.Timer(.1,lease.cancelled.set).start()
    with pytest.raises(worker.JobCancelled):
        worker._run_with_limits(5,lease,lambda:time.sleep(3))


def test_real_phreeqc_workflow_persists_simulation_provenance_and_observations(tmp_path,monkeypatch):
    pytest.importorskip("phreeqpython")
    from fastapi.testclient import TestClient

    from app.db.database import get_db
    from app.db.models import ScientificObservation, SimulationRun
    from app.main import app
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch);topic_id=topic.id;experiment_id=experiment.id;db.close()
    def get_test_db():
        session=sessions()
        try:yield session
        finally:session.close()
    app.dependency_overrides[get_db]=get_test_db
    try:
        with TestClient(app) as client:
            response=client.post("/api/workflows",json={"topic_id":topic_id,"experiment_id":experiment_id,"goal":"Check carbonate equilibrium and retain the model provenance","nodes":[
                {"key":"quality","tool_id":"experiment.data_quality.v1","inputs":{}},
                {"key":"equilibrium","tool_id":"phreeqc.aqueous_equilibrium.v1","depends_on":["quality"],"approval_confirmed":True,
                 "inputs":{"inputs":{"temperature_c":25,"pH":8.3,"totals_molal":{"Ca":0.001,"C(4)":0.001},"phases":["Calcite"]}}},
                {"key":"consumer","tool_id":"phreeqc.aqueous_equilibrium.v1","depends_on":["equilibrium"],"approval_confirmed":True,
                 "inputs":{"inputs":{"temperature_c":25,"pH":{"$ref":{"node":"equilibrium","path":"calculated_pH","unit":"pH","meaning":"calculated equilibrium pH"}},"totals_molal":{"Ca":0.002,"C(4)":0.001},"phases":["Calcite"]}}}]})
            assert response.status_code==202,response.text
            workflow_id=response.json()["id"]
            assert worker.run_once("phase3-test") is True
            assert worker.run_once("phase3-test") is True
            assert worker.run_once("phase3-test") is True
            state=client.get(f"/api/workflows/{workflow_id}?topic_id={topic_id}").json()
            assert state["status"]=="COMPLETED"
            assert [node["status"] for node in state["nodes"]]==["COMPLETED","COMPLETED","COMPLETED"]
            first_typed=state["nodes"][1]["output"]["typed_outputs"]["calculated_pH"]
            assert first_typed["review_status"]=="COMPUTED"
            assert first_typed["tool_id"]=="phreeqc.aqueous_equilibrium.v1"
            assert first_typed["tool_version"]
            assert first_typed["database_sha256"]
            assert state["nodes"][2]["output"]["handoff_provenance"][0]["value"]==first_typed["value"]
            assert state["nodes"][2]["output"]["result"]["input_pH"]==first_typed["value"]
            stored=sessions();simulation=stored.query(SimulationRun).order_by(SimulationRun.id).first()
            assert stored.query(SimulationRun).filter_by(status="completed").count()==2
            assert simulation.status=="completed"
            assert simulation.result_json["provenance"]["tool_id"]=="phreeqc.aqueous_equilibrium.v1"
            assert simulation.result_json["saturation_indices"][0]["phase"]=="Calcite"
            assert stored.query(ScientificObservation).filter_by(source_type="SIMULATION",review_status="COMPUTED").count()>=3
            stored.close()
    finally:
        app.dependency_overrides.clear();engine.dispose()


def test_phreeqc_planner_requires_explicit_approval_then_enqueues_real_dag(tmp_path,monkeypatch):
    pytest.importorskip("phreeqpython")
    from fastapi.testclient import TestClient

    from app.db.database import get_db
    from app.main import app
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch);topic_id=topic.id;experiment_id=experiment.id;db.close()
    def get_test_db():
        session=sessions()
        try:yield session
        finally:session.close()
    app.dependency_overrides[get_db]=get_test_db
    request={"topic_id":topic_id,"experiment_id":experiment_id,"goal":"PHREEQC 수용액 화학종 평형 계산",
        "simulation_inputs":{"temperature_c":25,"pH":8.3,"totals_molal":{"Ca":0.001,"C(4)":0.001},"phases":["Calcite"]}}
    try:
        with TestClient(app) as client:
            preview=client.post("/api/workflows/plan",json=request)
            assert preview.status_code==202,preview.text
            assert preview.json()["action"]=="REQUIRES_REVIEW"
            assert preview.json()["nodes"]
            assert not preview.json()["executable"]
            queued=client.post("/api/workflows/plan",json={**request,"enqueue":True,"approval_confirmed":True})
            assert queued.status_code==202,queued.text
            workflow_id=queued.json()["workflow"]["id"]
            assert worker.run_once("planner-phreeqc-test") is True
            assert worker.run_once("planner-phreeqc-test") is True
            state=client.get(f"/api/workflows/{workflow_id}?topic_id={topic_id}").json()
            assert state["status"]=="COMPLETED"
            assert state["nodes"][1]["output"]["result"]["aqueous_species"]
    finally:
        app.dependency_overrides.clear();engine.dispose()


def test_two_dags_reuse_one_completed_phreeqc_calculation(tmp_path,monkeypatch):
    pytest.importorskip("phreeqpython")
    from app.db.models import SimulationRun
    from app.services.simulation.cache import phreeqc_cache_identity
    from app.services.tool_registry import ToolRegistry
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    from app.services.tool_adapters import PHREEQCAdapter
    inputs=PHREEQCAdapter().validate_inputs({"temperature_c":25,"pH":8.3,"totals_molal":{"Ca":0.001,"C(4)":0.001},"phases":["Calcite"]})
    key,_=phreeqc_cache_identity(tool_id="phreeqc.aqueous_equilibrium.v1",
        tool_version=ToolRegistry().get("phreeqc.aqueous_equilibrium.v1").version,topic_id=topic.id,
        experiment_id=experiment.id,process_step_id=None,parameters=inputs)
    monkeypatch.setattr("app.worker.SessionLocal",sessions)
    monkeypatch.setattr(worker,"ROOT",__import__("pathlib").Path(__file__).resolve().parents[1])
    from app.db.models import WorkflowNode, WorkflowRun
    now=utc_now_naive()
    first=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="first equilibrium",status="QUEUED",graph_json={},created_at=now)
    second=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="repeat equilibrium",status="QUEUED",graph_json={},created_at=now)
    db.add_all([first,second]);db.flush()
    for flow,key_name in ((first,"calc-a"),(second,"calc-b")):
        db.add(WorkflowNode(workflow_id=flow.id,node_key=key_name,tool_id="phreeqc.aqueous_equilibrium.v1",
            dependency_keys=[],input_json={"inputs":inputs},approval_confirmed=True,created_at=now))
    db.commit();db.close()
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes=list(pool.map(worker.run_once,("cache-worker-a","cache-worker-b")))
    assert outcomes==[True,True]
    worker.refresh_cached_workflow_nodes()
    db=sessions();runs=db.query(SimulationRun).all();nodes=db.query(WorkflowNode).order_by(WorkflowNode.id).all()
    assert len(runs)==1 and runs[0].idempotency_key==key and runs[0].status=="completed"
    assert [node.status for node in nodes]==["COMPLETED","COMPLETED"]
    assert nodes[0].result_id==nodes[1].result_id==runs[0].id
    assert sorted(node.output_json["cache_reused"] for node in nodes)==[False,True]
    for node in nodes:
        typed=node.output_json["typed_outputs"]["calculated_pH"]
        assert typed["review_status"]=="COMPUTED"
        assert typed["source_id"].startswith(f"simulation-run:{runs[0].id}:")
        assert typed["tool_id"]=="phreeqc.aqueous_equilibrium.v1"
        assert typed["tool_version"]==ToolRegistry().get("phreeqc.aqueous_equilibrium.v1").version
        assert typed["database_sha256"]
        assert typed["parent_data_ids"]==[f"experiment:{runs[0].experiment_id}"]
    db.close();engine.dispose()


def test_forced_worker_process_death_recovers_expired_lease_and_fences_old_owner(tmp_path,monkeypatch):
    import time
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    flow=WorkflowRun(topic_id=topic.id,experiment_id=experiment.id,goal="crash recovery",status="QUEUED",graph_json={},created_at=utc_now_naive())
    db.add(flow);db.flush();db.add(WorkflowNode(workflow_id=flow.id,node_key="quality",tool_id="experiment.data_quality.v1",dependency_keys=[],input_json={},created_at=utc_now_naive()))
    db.commit();node_id=db.query(WorkflowNode).one().id;db.close();engine.dispose()
    db_path=tmp_path/"worker.db";env={**os.environ,"LAB_PROCESS_DB_PATH":str(db_path)}
    backend_dir=os.path.dirname(os.path.dirname(__file__))
    script="import time; from app import worker; worker._execute_node=lambda *args: time.sleep(120); worker.run_once('doomed-worker')"
    process=subprocess.Popen([sys.executable,"-c",script],cwd=backend_dir,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    generation=None
    try:
        for _ in range(100):
            check_engine=create_engine(f"sqlite:///{db_path}");check_session=sessionmaker(bind=check_engine)()
            node=check_session.get(WorkflowNode,node_id)
            if node and node.status=="RUNNING": generation=node.lease_generation
            check_session.close();check_engine.dispose()
            if generation is not None: break
            if process.poll() is not None: break
            time.sleep(.05)
        assert generation is not None,"worker never claimed its durable job"
        process.kill();process.wait(timeout=10)
        check_engine=create_engine(f"sqlite:///{db_path}");check_session=sessionmaker(bind=check_engine)()
        node=check_session.get(WorkflowNode,node_id);node.lease_expires_at=utc_now_naive().replace(year=2000);check_session.commit();check_session.close();check_engine.dispose()
        recovered_engine=create_engine(f"sqlite:///{db_path}")
        monkeypatch.setattr(worker,"SessionLocal",sessionmaker(bind=recovered_engine))
        worker.recover_expired_leases()
        worker._finish_node(node_id,"doomed-worker",generation,"FAILED","LATE_WRITE","stale worker result")
        db_path_engine=create_engine(f"sqlite:///{db_path}");saved_session=sessionmaker(bind=db_path_engine)();saved=saved_session.get(WorkflowNode,node_id)
        assert saved.status=="REQUIRES_REVIEW" and saved.error_code=="LEASE_EXPIRED"
        saved_session.close();db_path_engine.dispose();recovered_engine.dispose()
    finally:
        if process.poll() is None: process.kill();process.wait(timeout=10)


def test_goal_planner_creates_and_runs_xrd_dag_with_fixture_file(tmp_path,monkeypatch):
    import hashlib
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.db.database import get_db
    from app.db.models import MaterialAnalysisRun
    from app.main import app
    engine,sessions,db,topic,experiment=_db(tmp_path,monkeypatch)
    # This test owns both its database and source/artifact root. Never touch
    # the application's live `data/material-analysis` directory.
    isolated_root=tmp_path/"isolated-app"
    monkeypatch.setattr(worker,"ROOT",isolated_root)
    monkeypatch.setattr(worker,"DATA_ROOT",isolated_root/"data")
    data_root=isolated_root/"data"/"material-analysis"
    data_root.mkdir(parents=True,exist_ok=True)
    original=data_root/f"planner-fixture-{os.getpid()}.xy"
    content=b"10 12\n11 10\n12 100\n13 11\n14 9\n"
    original.write_bytes(content)
    run=MaterialAnalysisRun(topic_id=topic.id,experiment_id=experiment.id,modality="xrd",tool_id="xrd.local_peaks.v1",
        filename=original.name,sha256=hashlib.sha256(content).hexdigest(),original_path=str(original),
        result_json={"provenance":{"parameters":{"xrd_x_unit":"2theta_deg"}}},analysis_status="pending")
    db.add(run);db.commit();run_id=run.id;source_sha=run.sha256;topic_id=topic.id;experiment_id=experiment.id;db.close()
    def get_test_db():
        session=sessions()
        try:yield session
        finally:session.close()
    app.dependency_overrides[get_db]=get_test_db
    try:
        with TestClient(app) as client:
            response=client.post("/api/workflows/plan",json={"topic_id":topic_id,"experiment_id":experiment_id,"goal":"Analyze XRD diffraction peaks"})
            assert response.status_code==202,response.text
            plan=response.json()
            assert plan["action"]=="RUN_ANALYSIS" and plan["executable"]
            assert plan["nodes"][1]["inputs"]["analysis_run_id"]==run_id
            queued=client.post("/api/workflows/plan",json={"topic_id":topic_id,"experiment_id":experiment_id,
                "goal":"Analyze XRD diffraction peaks","enqueue":True})
            assert queued.status_code==202,queued.text
            workflow_id=queued.json()["workflow"]["id"]
            assert worker.run_once("planner-test")
            assert worker.run_once("planner-test")
            status=client.get(f"/api/workflows/{workflow_id}?topic_id={topic_id}").json()
            assert status["status"]=="COMPLETED",status
            db=sessions();stored=db.get(MaterialAnalysisRun,run_id)
            assert stored.analysis_status=="completed"
            assert stored.result_json["analysis_provenance"]["original_sha256"]==source_sha
            node=status["nodes"][1]
            assert node["output"]["typed_outputs"]["observed_peaks.0.x"]["unit"]=="2theta_deg"
            db.close()
    finally:
        app.dependency_overrides.clear();engine.dispose()
        original.unlink(missing_ok=True)
