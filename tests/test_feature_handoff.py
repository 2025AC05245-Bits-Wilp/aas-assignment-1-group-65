"""Cross-stage regression tests. The first tests use a capture sink, not Parquet I/O."""
import copy
import json
from pathlib import Path
import sys
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
from src.feature_handoff import build_contract, write_contract
from src import quality_gates
from src.ingestion import run_ingestion
from src.document_parser import run_document_parsing
from src.skill_extractor import run_skill_extraction
from src.reconciliation import run_reconciliation
sys.path.insert(0,str(ROOT/'04_feature_engineering/src'))
sys.path.insert(0,str(ROOT/'05_customised_plan/src'))
from feature_logic import compute_features
from plan_engine import build_plan
from schedule_engine import schedule_plan


def load(path): return json.loads((ROOT/path).read_text())


@pytest.fixture
def contract_input(tmp_path, monkeypatch):
    # Real ingestion/parsing/reconciliation/validation, with an in-memory capture sink because
    # these regression tests focus on business-data flow. Separate storage tests exercise Parquet.
    cfg=load('config/pipeline_config.json')
    for key in ('bronze_path','staging_path','silver_path','quarantine_path','quality_report_path','log_path'):
        cfg[key]=str(tmp_path/cfg[key])
    for key in ('input_path','quality_rules_path','document_mapping_path','rbac_policy_path'):
        cfg[key]=str(ROOT/cfg[key])
    monkeypatch.chdir(tmp_path)
    (tmp_path/'config').mkdir()
    for name in ('skill_dictionary.json','document_mapping.json'):
        (tmp_path/'config'/name).write_text((ROOT/'config'/name).read_text())
    run='integration-test'
    assert run_ingestion(cfg,run)['failed']==0
    assert run_document_parsing(cfg,run)['failed']==0
    assert run_skill_extraction(cfg,run)['failed']==0
    assert run_reconciliation(cfg,run)['failed']==0
    tables={}
    def capture(records, table_name, config, run_id, validation_status):
        from src.feature_handoff import decode
        tables[table_name]=[{k:decode(v) for k,v in r.items()} for r in records]
    monkeypatch.setattr(quality_gates,'write_silver_table',capture)
    result=quality_gates.run_quality_gates(cfg,run)
    assert result['failed']==0
    assert {r['employee_id'] for r in tables['employees']}=={'E001','E002','E003'}
    links=yaml.safe_load((ROOT/'06_orchestration/config/orchestration.yaml').read_text())['case_links'][:3]
    return tables,links,load('config/feature_handoff.json'),load('config/skill_dictionary.json')


def test_validated_competencies_and_rubrics_flow(contract_input):
    cases,cat=build_contract(*contract_input)
    cfg=yaml.safe_load((ROOT/'04_feature_engineering/config/scoring_config.yaml').read_text())
    expected={'NH-001':{'M01','M02','M03','M04'},'PR-002':{'M05','M06','M07','M08'},'PC-003':{'M09','M10','M11','M12'}}
    for case in cases:
        result=compute_features(case,cat,cfg)
        plan=build_plan(case,result,cat)
        assert set(result.audit['required_modules'])==expected[case['entity_id']]
        assert all(m['evaluation']['rubric_id'] for m in plan['modules'])
        assert plan['approval_status']=='PENDING_REVIEW'
        assert plan['source_refs']['employee']==case['employee_id']
    assert cases[0]['resume']['skills']['React']==3


def test_changed_silver_skill_changes_features(contract_input):
    tables,links,policy,dictionary=contract_input
    cases,cat=build_contract(tables,links,policy,dictionary)
    cfg=yaml.safe_load((ROOT/'04_feature_engineering/config/scoring_config.yaml').read_text())
    first=compute_features(cases[0],cat,cfg)
    changed=copy.deepcopy(tables); changed['employees'][0]['skills']['React']=4
    cases2,cat2=build_contract(changed,links,policy,dictionary)
    second=compute_features(cases2[0],cat2,cfg)
    assert second.values['requirement_coverage']>first.values['requirement_coverage']


def test_unapproved_candidate_does_not_change_jd(contract_input):
    tables,links,policy,dictionary=contract_input
    policy=copy.deepcopy(policy); policy['synthetic_approvals']=[]
    cases,_=build_contract(tables,links,policy,dictionary)
    assert 'Internal CI/CD' not in {r['skill'] for r in cases[0]['jd']['required_skills']}
    assert cases[0]['requirement_candidates'][0]['approval_status']=='PENDING_REVIEW'


def test_undated_snapshot_not_used_for_earlier_backtest(contract_input):
    cases,cat=build_contract(*contract_input)
    cfg=yaml.safe_load((ROOT/'04_feature_engineering/config/scoring_config.yaml').read_text())
    with pytest.raises(ValueError,match='No visible'):
        compute_features(cases[0],cat,cfg,as_of='2026-12-13')


def test_signed_off_module_preserved_and_future_prerequisites(tmp_path):
    plan={'entity_id':'X','plan_version':'p1','target_deadline':None,'modules':[
        {'sequence':1,'module_id':'A','prerequisites':[],'estimated_hours':4},
        {'sequence':2,'module_id':'B','prerequisites':['A'],'estimated_hours':4}]}
    fixed=[{'module_id':'A','start_date':'2026-12-15','end_date':'2026-12-18','completed_at':'2026-12-21','signed_off_by':'Synthetic SME'}]
    revised=schedule_plan(plan,'2026-12-15',6,[], 'v2', completed=fixed,reschedule_from='2026-12-22')
    assert revised['scheduled_modules'][0]['completion_status']=='COMPLETED'
    assert revised['scheduled_modules'][0]['evaluation_checkpoint']=='2026-12-21'
    assert revised['scheduled_modules'][1]['start_date']>'2026-12-21'
    assert revised['completion_date']==revised['scheduled_modules'][-1]['evaluation_checkpoint']


def test_integrated_scripts_and_operational_snapshot(contract_input,tmp_path):
    import shutil, subprocess
    from src.operational_store import publish_plan_snapshots, get_connection
    cases,cat=build_contract(*contract_input)
    workspace=tmp_path/'workspace'; workspace.mkdir()
    for d in ('04_feature_engineering','05_customised_plan'):
        shutil.copytree(ROOT/d,workspace/d,ignore=shutil.ignore_patterns('outputs','__pycache__','tests'))
    data=workspace/'04_feature_engineering/data'
    (data/'cases.json').write_text(json.dumps(cases))
    (data/'module_catalogue.json').write_text(json.dumps(cat))
    for script in ('04_feature_engineering/src/run_pipeline.py','05_customised_plan/src/run_part5.py'):
        proc=subprocess.run([sys.executable, str(workspace/script)],cwd=workspace,capture_output=True,text=True)
        assert proc.returncode==0, proc.stderr
    report=json.loads((workspace/'04_feature_engineering/outputs/feature_report.json').read_text())
    assert report['source_kind']=='validated_silver' and not report['failed_proofs']
    out=json.loads((workspace/'05_customised_plan/outputs/part5_demo_outputs.json').read_text())
    assert len(out['plans'])==3
    for k,v in out['plans'].items():
        assert v['uncovered_skills']==[]
        assert out['disrupted_timelines'][k]['completion_date']>=out['baseline_timelines'][k]['completion_date']
    db=tmp_path/'operational.db'
    assert publish_plan_snapshots(db,out['plans'],out['disrupted_timelines'],{})==3
    with get_connection(db) as conn:
        assert conn.execute('select count(*) from plan_versions').fetchone()[0]==3
    # Capture-mode evidence for the documentation: only written when explicitly requested.
    import os
    dest=os.getenv('SKILLPATH_CAPTURE_EVIDENCE')
    if dest:
        dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
        for path in (workspace/'04_feature_engineering/outputs/feature_report.json',workspace/'04_feature_engineering/outputs/feature_vectors.csv',workspace/'05_customised_plan/outputs/part5_demo_outputs.json',workspace/'05_customised_plan/outputs/part5_comparison.csv'):
            shutil.copy2(path,dest/path.name)
        tables=contract_input[0]
        (dest/'quality_capture_summary.json').write_text(json.dumps({k:len(v) for k,v in tables.items()},indent=2))
