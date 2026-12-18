"""Validated Silver -> shared feature contract. No competency or rubric comes from the standalone fixtures."""
from datetime import date, timedelta
from pathlib import Path
import json
from src.skill_extractor import extract_skills

PASS = {'PASSED', 'PASSED_WITH_FALLBACK'}


def decode(value):
    if isinstance(value, str) and value.startswith(('{', '[')):
        try: return json.loads(value)
        except ValueError: pass
    return value


def read_tables(path):
    import pandas as pd
    tables = {}
    for file in sorted(Path(path).glob('*.parquet')):
        frame = pd.read_parquet(file)
        tables[file.stem] = [{k: decode(v) for k, v in row.items() if v is not None}
                             for row in frame.astype(object).where(pd.notna(frame), None).to_dict('records')]
    return tables


def build_contract(tables, links, policy, dictionary):
    """Pure adapter; reject missing required dependencies instead of silently using unrelated fixtures."""
    rows = {k: [r for r in v if r.get('quality_status') in PASS] for k,v in tables.items()}
    as_of = policy['snapshot_as_of']; start = date.fromisoformat(policy['plan_start_date'])
    def stamp(r):
        return max(str(r.get('source_event_at') or as_of)[:10], str(r.get('available_at') or r.get('source_event_at') or as_of)[:10])
    def visible(r): return stamp(r) <= as_of
    def get(table, **match):
        return [r for r in rows.get(table, []) if visible(r) and all(r.get(k)==v for k,v in match.items())]
    def one(table, **match):
        found=get(table,**match)
        if len(found)!=1: raise ValueError(f'Expected one validated {table} record for {match}, got {len(found)}')
        return found[0]
    def req(skills): return [{'skill':k,'level':v,'weight':1} for k,v in sorted(skills.items())]
    cat=[]
    for m in get('learning_catalogue'):
        lo,hi=policy['module_levels'][m['module_id']]
        r=one('rubrics',rubric_id=m['rubric_id'],module_id=m['module_id'])
        cat.append(dict(id=m['module_id'],skill=m['skill'],title=m['title'],hours=m['duration_hours'],
                        level_from=lo,level_to=hi,prerequisites=m['prerequisites'],ts=max(stamp(m),stamp(r)),
                        module_version=m['version'],rubric=r))
    ids={m['id'] for m in cat}
    if len(ids)!=len(cat) or any(set(m['prerequisites'])-ids for m in cat): raise ValueError('Invalid validated catalogue')
    cases=[]
    for link in links:
        eid=link['employee_id']; em=one('employees',employee_id=eid)
        jd=one('job_descriptions',jd_id=em['jd_id'],version=em['jd_version'])
        av=one('availability',employee_id=eid)
        ls=get('leave_and_shifts',employee_id=eid); ls=ls[0] if ls else {}
        hours=float(av['weekly_learning_hours']); work=float(ls.get('weekly_working_hours',40))
        # Availability is protected learning time, not a fabricated performance measurement.
        schedule={'ts':max(stamp(av),stamp(ls)), 'contracted_hours':work,'committed_hours':max(0,work-hours),
                  'protected_weekly_hours':hours,'shift_pattern':ls.get('shift',av.get('shift','unknown')),
                  'shift_duty_hours':0,'leave':[],'calendar':[]}
        # The fixture has aggregate leave hours without dates: conservatively reduce baseline capacity.
        if ls.get('approved_leave_hours',0):
            schedule['protected_weekly_hours']=max(0,hours*(1-float(ls['approved_leave_hours'])/max(work,1)))
        docs=get('documents',employee_id=eid); known={}; extra=[]
        skills=dict(jd['required_skills'])
        for doc in docs:
            if doc['source_type'] not in ('week1_notes','meeting_transcript','poc_brief'): continue
            for item in extract_skills(doc['content_masked'], dictionary):
                skill=item['skill']
                if skill not in jd['required_skills']:
                    known.setdefault(skill,[]).append(doc)
        for skill, evidence in sorted(known.items()):
            approval=next((a for a in policy.get('synthetic_approvals',[]) if a['employee_id']==eid and a['skill']==skill and a['jd_id']==jd['jd_id'] and a['jd_version']==jd['version'] and a['approved_at']<=as_of and a.get('approved_by') and any(d['source_type']==a['source_type'] and stamp(d)<=a['approved_at'] for d in evidence)),None)
            if approval: skills[skill]=approval['required_level']
            extra.append({'skill':skill,'in_jd':False,'criticality':2,'approval_status':'APPROVED_SYNTHETIC' if approval else 'PENDING_REVIEW','approval':approval,'sources':[d['source_file'] for d in evidence]})
        role_ts=max([stamp(jd)]+[a['approval']['approved_at'] for a in extra if a['approval']])
        rec={'case_id':link['case_id'],'entity_id':link['case_id'],'employee_id':eid,'track':em['journey'], 'as_of':as_of,
             'target_role_name':em['target_role'],'source_kind':'validated_silver','source_run_id':em.get('run_id'), 'labels':{},'schedule':schedule,
             'requirement_candidates':extra,'project_history':[{'project_id':r['project_id'],'skills_used':r['skills_used'],'delivery_status':r['delivery_status'],'ts':stamp(r)} for r in get('project_history',employee_id=eid)],
             'source_refs':{'employee':eid,'jd':jd['jd_id'],'jd_version':jd['version'],'documents':[d['source_file'] for d in docs]},
             'quality_status':em['quality_status']}
        # Workload change is a separate dated event, not a baseline competency input.
        changes=get('schedule_events',employee_id=eid)
        if changes:
            change=changes[0]; monday=start-timedelta(days=start.weekday())
            rec['schedule_change']={'event_id':change['event_id'],'type':'capacity_override',
                'start':(monday+timedelta(weeks=int(change['start_week'])-1)).isoformat(),
                'end':(monday+timedelta(weeks=int(change['end_week']))-timedelta(days=1)).isoformat(),
                'weekly_hours':change['updated_weekly_hours'],'source':'validated Silver schedule_events'}
        # Keep source references stable across identical runs; run ID is tracked by manifest instead.
        rec.pop('source_run_id')
        if em['journey']=='onboarding':
            iv=get('interview_feedback',employee_id=eid)
            rec.update(jd={'jd_version':jd['version'],'ts':role_ts,'required_skills':req(skills),'responsibilities':list(jd['required_skills'])},
                       resume={'ts':stamp(em),'skills':em['skills']},
                       interview={'ts':max([stamp(r) for r in iv],default=as_of),'positives':[{'strength':min(3,r['rating']-2)} for r in iv if r['rating']>=3], 'improvements':[{'severity':min(3,3-r['rating'])} for r in iv if r['rating']<3]},
                       week1_unsaid={'ts':max([stamp(d) for d in docs],default=as_of),'items':extra})
        elif em['journey']=='promotion':
            matrix=one('competency_matrix',role=jd['role']); matrix_skills={r['skill']:r['required_level'] for r in matrix['competencies']}
            if matrix_skills!=jd['required_skills']: raise ValueError('Target JD and competency matrix disagree')
            current=one('job_descriptions',jd_id=em['current_jd_id'],version=em['current_jd_version'])
            rec.update(target_role={'jd_version':jd['version'],'ts':max(role_ts,stamp(matrix)),'competency_matrix':req(skills)},current_jd={'id':current['jd_id'],'version':current['version'],'ts':stamp(current),'required_skills':current['required_skills']},
                       competency_snapshots=[{'ts':stamp(em),'levels':em['skills']}],
                       appraisals=[{'ts':stamp(r),'rating':r['overall_rating'],'improvements':[{'severity':min(3,max(0,skills.get(s,0)-r['competencies'].get(s,0)))} for s in r.get('development_areas',[])]} for r in get('appraisals',employee_id=eid)],
                       feedback_360=[{'ts':stamp(r),'score':r['rating']} for r in get('feedback_360',employee_id=eid)],delivery=None)
        else:
            brief=one('documents',employee_id=eid,source_type='poc_brief'); ms=one('project_milestones',employee_id=eid)
            deadline=(start+timedelta(weeks=int(ms['target_week']))-timedelta(days=1)).isoformat()
            if ms.get('priority')=='high': schedule['calendar'].append({'ts':stamp(ms),'type':'poc_demo','start':deadline,'end':deadline})
            rec.update(brief={'jd_version':jd['version'],'ts':max(role_ts,stamp(brief),stamp(ms)),'target_skills':req(skills),'deadline':(start+timedelta(weeks=int(ms['target_week']))-timedelta(days=1)).isoformat()},skill_profile={'ts':stamp(em),'skills':em['skills']})
        cases.append(rec)
    return cases, cat


def write_contract(silver_dir, workspace, admitted, repo):
    repo=Path(repo); workspace=Path(workspace)
    policy=json.loads((repo/'config/feature_handoff.json').read_text())
    dictionary=json.loads((repo/'config/skill_dictionary.json').read_text())
    cases,cat=build_contract(read_tables(silver_dir),admitted,policy,dictionary)
    data=workspace/'04_feature_engineering/data'
    (data/'cases.json').write_text(json.dumps(cases,indent=2),encoding='utf-8')
    (data/'module_catalogue.json').write_text(json.dumps(cat,indent=2),encoding='utf-8')
    return cases,cat
