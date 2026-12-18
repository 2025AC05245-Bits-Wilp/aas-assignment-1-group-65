"""On-demand draft retrieval/recomputation for one employee of the active integrated release."""
import argparse
import json
from pathlib import Path
import sys
import yaml

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('employee_id'); args=p.parse_args()
    run_root=ROOT/'06_orchestration/runs'
    active=json.loads((run_root/'active_release.json').read_text())
    ws=run_root/active['run_id']/'workspace'
    t4=ws/'04_feature_engineering';t5=ws/'05_customised_plan'
    sys.path[:0]=[str(t4/'src'),str(t5/'src')]
    from feature_logic import compute_features
    from plan_engine import build_plan
    cases=json.loads((t4/'data/cases.json').read_text())
    case=next((c for c in cases if c.get('employee_id')==args.employee_id),None)
    if case is None: raise SystemExit('No validated record for employee in active release')
    if case.get('source_kind')!='validated_silver': raise SystemExit('Run corrected pipeline first')
    cat=json.loads((t4/'data/module_catalogue.json').read_text())
    cfg=yaml.safe_load((t4/'config/scoring_config.yaml').read_text())
    plan=build_plan(case,compute_features(case,cat,cfg),cat)
    print(json.dumps(plan,indent=2))

if __name__=='__main__':main()
