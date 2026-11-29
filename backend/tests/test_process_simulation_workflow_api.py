from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import worker
from app.db.database import Base, get_db
from app.db.models import ExperimentMaterial, SimulationRun, WorkflowNode
from app.services.simulation.solution_properties import estimate_solvent_matrix_properties
from app.main import app


def test_real_process_input_plan_enqueues_and_executes_spin_to_drying_dag(tmp_path,monkeypatch):
    engine=create_engine(f"sqlite:///{tmp_path/'process-simulations.db'}",connect_args={"check_same_thread":False,"timeout":20})
    sessions=sessionmaker(bind=engine,autoflush=False,autocommit=False)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(worker,"SessionLocal",sessions)
    def get_test_db():
        db=sessions()
        try: yield db
        finally: db.close()
    app.dependency_overrides[get_db]=get_test_db
    try:
        with TestClient(app) as client:
            topic=client.post('/api/topics',json={"name":"Process simulation chain","description":""}).json()
            experiment=client.post('/api/experiments',json={"topic_id":topic['id'],"name":"Coating run","target":"film","status":"success",
                "steps":[{"name":"Magnetic stirring"},{"name":"Spin coat","variables":[{"name":"Coating cycles","value":"2","unit":"cycles"}]},{"name":"Drying"},{"name":"Thermal treatment"}]}).json()
            materials=[{"name":"Ethanol","amount":"20","unit":"mL","role":"solvent"},
                {"name":"MEA","amount":"36","unit":"μL","role":"stabilizer"},
                {"name":"Zinc acetate dihydrate","amount":"0.2223","unit":"g","role":"precursor"}]
            db=sessions()
            try:
                for item in materials: db.add(ExperimentMaterial(experiment_id=experiment['id'],**item))
                db.commit()
            finally: db.close()
            property_estimate=estimate_solvent_matrix_properties(materials)
            assert property_estimate
            steps={step['name']:step['id'] for step in experiment['steps']}
            payload={"topic_id":topic['id'],"experiment_id":experiment['id'],"goal":"spin coating then film drying and stir bar descriptors","enqueue":True,
                "simulation_inputs":{"process_step_ids":{"stirring":steps['Magnetic stirring'],"spin":steps['Spin coat'],"drying":steps['Drying'],"thermal":steps['Thermal treatment']},
                    "spin":{"substrate_length_mm":25,"substrate_width_mm":25,"dispensed_volume_ml":0.05,
                        "density_kg_m3":property_estimate['density_kg_m3'],"dynamic_viscosity_pa_s":property_estimate['dynamic_viscosity_pa_s'],"coating_cycles":2,
                        "spin_program":[{"rpm":500,"duration_s":5},{"rpm":3000,"duration_s":30}]},
                    "use_recorded_solvent_estimate":True,
                    "stir_bar":{"bar_length_mm":25,"bar_diameter_mm":8,"rpm":500,
                        "liquid_density_kg_m3":property_estimate['density_kg_m3'],
                        "dynamic_viscosity_pa_s":property_estimate['dynamic_viscosity_pa_s']},
                    "drying":{"solids_volume_fraction":0.04,"solid_molar_volume_m3_mol":0.0001,
                        "solvents":[{"solvent_id":"ethanol","volume_fraction":1}],"temperature_c":25,
                        "mass_transfer_m_s":0.001,"duration_s":120},
                    "thermal":{"ambient_temperature_c":25,"anneal_temperature_c":130,"ramp_rate_c_min":0,"hold_time_min":5}}}
            queued=client.post('/api/workflows/plan',json=payload)
            assert queued.status_code==202,queued.text
            workflow=queued.json()['workflow']
            assert [node['tool_id'] for node in workflow['nodes']]==[
                "experiment.data_quality.v1","coating.solvent.matrix.v1","coating.spin.ebp.v1","coating.drying.solvent.v1","coating.thermal.profile.v1","mixing.magnetic_stir_bar.v1"]
            thermal_node=workflow['nodes'][4]
            assert thermal_node['depends_on']==["film_drying"]
            assert all(worker.run_once("process-simulation-api-test") for _ in range(6))
            complete=client.get(f"/api/workflows/{workflow['id']}?topic_id={topic['id']}")
            assert complete.status_code==200
            assert complete.json()['status']=="COMPLETED",complete.json()
            assert all(node['status']=="COMPLETED" for node in complete.json()['nodes'])
            spin_node=next(node for node in complete.json()['nodes'] if node['key']=="spin_coating")
            property_node=next(node for node in complete.json()['nodes'] if node['key']=="solvent_properties")
            dry_node=next(node for node in complete.json()['nodes'] if node['key']=="film_drying")
            stir_node=next(node for node in complete.json()['nodes'] if node['tool_id']=="mixing.magnetic_stir_bar.v1")
            db=sessions()
            try:
                runs=db.query(SimulationRun).filter_by(experiment_id=experiment['id']).order_by(SimulationRun.id).all()
                assert len(runs)==5
                assert runs[0].model_id=="coating.solvent.matrix.v1"
                assert runs[0].result_json['model']['status']=="SCREENING_ESTIMATE_SOLUTE_EXCLUDED"
                assert f"experiment-material:{db.query(ExperimentMaterial).filter_by(experiment_id=experiment['id']).first().id}" in runs[0].result_json['provenance']['parent_data_ids']
                assert property_node['output']['typed_outputs']['properties.density_kg_m3']['model_status']=="SCREENING_ESTIMATE_SOLUTE_EXCLUDED"
                assert runs[1].input_json['density_kg_m3']==property_node['output']['result']['properties']['density_kg_m3']
                assert runs[2].input_json['wet_thickness_um']==spin_node['output']['result']['results']['end_of_spin_wet_thickness_um']
                assert dry_node['output']['handoff_provenance'][0]['source_id'].startswith(f"simulation-run:{runs[1].id}:")
                assert runs[3].model_id=="coating.thermal.profile.v1"
                assert runs[4].model_id=="mixing.magnetic_stir_bar.v1"
                assert runs[4].input_json["liquid_density_kg_m3"]==property_node['output']['result']['properties']['density_kg_m3']
                assert runs[4].input_json["dynamic_viscosity_pa_s"]==property_node['output']['result']['properties']['dynamic_viscosity_pa_s']
                assert runs[4].process_step_id==steps['Magnetic stirring']
                assert stir_node['output']['typed_outputs']['results.bar_tip_speed_m_s']['value']>0
                assert any(item['source_id'].startswith(f"simulation-run:{runs[0].id}:") for item in stir_node['output']['handoff_provenance'])
                assert db.query(WorkflowNode).filter_by(workflow_id=workflow['id'],status="COMPLETED").count()==6
            finally: db.close()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
