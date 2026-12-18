"""Optional publication of a successful run's validated knowledge and competency records.
Run from repo root: python -m scripts.publish_run_stores --run-id <run_id>.
Never indexes private resumes, interview text, appraisal notes or employee-specific briefs.
"""
import argparse
import json
from pathlib import Path
from src.feature_handoff import read_tables

ROOT = Path(__file__).resolve().parents[1]
PASS = {'PASSED', 'PASSED_WITH_FALLBACK'}


def build_publication_records(cases, tables):
    facts, documents = [], []
    for case in cases:
        if case.get('source_kind') != 'validated_silver':
            raise ValueError('Publication requires validated integrated cases')
        track = case['track']
        if track == 'onboarding':
            req, have = case['jd']['required_skills'], case['resume']['skills']
        elif track == 'promotion':
            req, have = case['target_role']['competency_matrix'], case['competency_snapshots'][-1]['levels']
        else:
            req, have = case['brief']['target_skills'], case['skill_profile']['skills']
        for item in req:
            facts.append({'employee_id':case['employee_id'], 'skill':item['skill'],
                          'current_level':have.get(item['skill'],0), 'required_level':item['level']})
    for jd in tables.get('job_descriptions', []):
        if jd.get('quality_status') in PASS:
            documents.append({'document_id':f"{jd['jd_id']}-{jd['version']}", 'source':'job_descriptions',
                              'version':str(jd['version']), 'text':f"{jd['role']}. Required skills: {json.dumps(jd['required_skills'])}"})
    for rubric in tables.get('rubrics', []):
        if rubric.get('quality_status') in PASS:
            documents.append({'document_id':f"{rubric['rubric_id']}-{rubric['version']}", 'source':'rubrics',
                              'version':str(rubric['version']), 'text':f"Module {rubric['module_id']}. {rubric['practical_task']} Criteria: {json.dumps(rubric['criteria'])}. Pass {rubric['pass_threshold']}%. Reviewer {rubric['reviewer_role']}."})
    for doc in tables.get('documents', []):
        if doc.get('quality_status') in PASS and doc.get('source_type')=='knowledge_transfer' and not doc.get('employee_id'):
            documents.append({'document_id':doc['source_checksum'], 'source':doc['source_file'], 'version':str(doc['source_version']), 'text':doc['content_masked']})
    return facts, documents


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id',required=True)
    args=parser.parse_args()
    import re
    if not re.fullmatch(r'[A-Za-z0-9_-]+',args.run_id): parser.error('invalid run ID')
    import pandas as pd
    from src.warehouse import initialize_warehouse, load_competencies, get_skill_gap_summary
    from src.vector_store import build_vector_store, search_documents
    run=ROOT/'06_orchestration/runs'/args.run_id
    manifest=json.loads((run/'manifest.json').read_text())
    if manifest['status']=='FAILED': raise SystemExit('Refusing to publish failed run')
    cfg=json.loads((ROOT/'config/pipeline_config.json').read_text())
    silver=ROOT/cfg['silver_path']/manifest.get('pipeline_run_id',args.run_id)
    cases=json.loads((run/'workspace/04_feature_engineering/data/cases.json').read_text())
    facts,docs=build_publication_records(cases,read_tables(silver))
    dest=run/'stores';dest.mkdir(exist_ok=True)
    parquet=dest/'competencies.parquet';pd.DataFrame(facts).to_parquet(parquet,index=False)
    db=dest/'warehouse.duckdb';initialize_warehouse(db);load_competencies(parquet,db,args.run_id)
    count=build_vector_store(docs,dest/'vector')
    print(get_skill_gap_summary(db,args.run_id).to_string(index=False))
    print('Indexed',count,'approved/reference documents; private employee notes excluded.')
    print(json.dumps(search_documents('AI document retrieval practical task',dest/'vector'),indent=2))

if __name__=='__main__': main()
