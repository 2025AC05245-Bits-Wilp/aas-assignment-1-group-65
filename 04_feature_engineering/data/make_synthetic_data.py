"""Generates the synthetic dataset for Task 4 (3 valid cases + 1 malformed case)."""
import json, pathlib

OUT = pathlib.Path(__file__).parent
AS_OF = "2026-12-14"

def sk(skill, level, weight):
    return {"skill": skill, "level": level, "weight": weight}

cases = [
 # ---------------- Case 1: New hire ----------------
 {
  "case_id": "CASE-1", "entity_id": "NH-001", "track": "onboarding", "as_of": AS_OF,
  "jd": {"jd_id": "JD-DE-L2", "jd_version": "v3.1", "role": "Data Engineer L2",
         "required_skills": [sk("python",4,3), sk("sql",3,2), sk("airflow",3,2),
                             sk("aws",3,2), sk("data_modeling",3,1), sk("communication",3,1)],
         "responsibilities": ["build_pipelines","own_dq_checks","oncall_rotation","document_designs"]},
  "resume": {"ts": "2026-11-10", "skills": {"python":4,"sql":3,"aws":2,"data_modeling":2,"communication":4}},
  "interview": {"ts": "2026-11-20", "overall_score": 4, "recommendation": "hire",
      "positives": [{"theme":"python","strength":3},{"theme":"communication","strength":2}],
      "improvements": [{"theme":"airflow","severity":3},{"theme":"data_modeling","severity":2}]},
  "week1_unsaid": {"ts": "2026-12-11", "items": [
      {"item":"legacy_etl_handoff","criticality":3,"in_jd":False},
      {"item":"weekly_stakeholder_sync","criticality":2,"in_jd":False},
      {"item":"jira_triage","criticality":1,"in_jd":True}]},
  "schedule": {"contracted_hours":40, "committed_hours":32, "shift_pattern":"day", "shift_duty_hours":0,
      "leave":[{"ts":"2026-12-05","start":"2027-01-01","end":"2027-01-02"}],
      "calendar":[
        {"ts":"2026-12-01","type":"release","start":"2026-12-28","end":"2027-01-08"},
        {"ts":"2026-12-20","type":"audit","start":"2027-01-11","end":"2027-01-15"}]},  # announced AFTER as_of -> must be ignored
  "labels": {}
 },
 # ---------------- Case 2: Internal promotion ----------------
 {
  "case_id": "CASE-2", "entity_id": "PR-002", "track": "promotion", "as_of": AS_OF,
  "target_role": {"jd_id":"JD-SDE-L4","jd_version":"v2.0","role":"Senior Engineer L4",
      "competency_matrix":[sk("system_design",4,3), sk("leadership",3,3), sk("mentoring",3,2),
                           sk("stakeholder_mgmt",3,2), sk("python",5,1)]},
  "competency_snapshots": [
      {"ts":"2026-01-10","levels":{"system_design":3,"leadership":2,"mentoring":1,"stakeholder_mgmt":2,"python":4}},
      {"ts":"2026-10-01","levels":{"system_design":3,"leadership":2,"mentoring":2,"stakeholder_mgmt":3,"python":5}}],
  "appraisals": [
      {"ts":"2026-02-15","cycle":"FY25-H2","rating":3.8,"improvements":[{"theme":"system_design","severity":2}]},
      {"ts":"2026-08-20","cycle":"FY26-H1","rating":4.2,"improvements":[{"theme":"leadership","severity":2}]},
      {"ts":"2027-02-15","cycle":"FY26-H2","rating":4.8,"improvements":[]}],   # FUTURE -> leakage if used
  "feedback_360": [{"ts":"2026-10-05","competency":"leadership","score":3.5},
                   {"ts":"2026-10-05","competency":"mentoring","score":3.0},
                   {"ts":"2026-10-05","competency":"stakeholder_mgmt","score":4.0}],
  "delivery": {"ts":"2026-12-01","story_points_90d":120,"calendar_working_days_90d":63,"available_days_90d":50},
  "schedule": {"contracted_hours":40,"committed_hours":30,"shift_pattern":"day","shift_duty_hours":0,
      "leave":[], "calendar":[{"ts":"2026-11-15","type":"quarter_close","start":"2026-12-21","end":"2026-12-31"}]},
  "labels": {"promotion_outcome":{"value":"promoted","available_at":"2027-04-01"}}
 },
 # ---------------- Case 3: PoC / work-stack shift ----------------
 {
  "case_id": "CASE-3", "entity_id": "PC-003", "track": "poc_shift", "as_of": AS_OF,
  "brief": {"ts":"2026-12-10","jd_id":"POC-GCP-17","jd_version":"v1.0","title":"GCP Vertex AI feature PoC",
      "deadline":"2027-01-22",
      "target_skills":[sk("gcp",3,3), sk("bigquery",3,3), sk("vertexai",2,2), sk("terraform",2,2), sk("python",3,1)]},
  "skill_profile": {"ts":"2026-11-30","skills":{"java":4,"spring":4,"postgres":3,"kubernetes":3,"python":3,"terraform":1}},
  "schedule": {"contracted_hours":40,"committed_hours":24,"shift_pattern":"rotational","shift_duty_hours":4,
      "leave":[{"ts":"2026-12-02","start":"2026-12-24","end":"2026-12-25"}],
      "calendar":[{"ts":"2026-12-10","type":"poc_demo","start":"2027-01-18","end":"2027-01-22"}]},
  "labels": {"poc_outcome":{"value":"success","available_at":"2027-02-05"}}
 },
 # ---------------- Case 4: intentionally malformed ----------------
 {
  "case_id": "CASE-4", "entity_id": "BAD-004", "track": "onboarding", "as_of": AS_OF,
  "jd": {"jd_id": "JD-DE-L2", "role": "Data Engineer L2",          # jd_version MISSING
         "required_skills": [sk("python",4,3)], "responsibilities": ["build_pipelines"]},
  "resume": {"ts":"2026-11-10","skills":{"python":4},
             "pan":"ABCDE1234F","contact":"ravi.k@example.com, +91 9876543210"},   # exposed PII
  "interview": {"ts":"2026-11-20","overall_score":5,"recommendation":"no_hire",      # contradictory
                "positives":[{"theme":"python","strength":3}],"improvements":[]},
  "week1_unsaid": {"ts":"2026-12-11","items":[]},
  "schedule": None,                                                                    # missing feed
  "labels": {}
 },
]

modules = [
 {"id":"PY-301","skill":"python","level_from":4,"level_to":5,"hours":10,"prerequisites":[]},
 {"id":"PY-201","skill":"python","level_from":3,"level_to":4,"hours":8,"prerequisites":[]},
 {"id":"SQL-201","skill":"sql","level_from":3,"level_to":4,"hours":8,"prerequisites":[]},
 {"id":"AIRFLOW-101","skill":"airflow","level_from":0,"level_to":2,"hours":8,"prerequisites":[]},
 {"id":"AIRFLOW-201","skill":"airflow","level_from":2,"level_to":3,"hours":10,"prerequisites":["AIRFLOW-101"]},
 {"id":"DM-101","skill":"data_modeling","level_from":0,"level_to":2,"hours":6,"prerequisites":[]},
 {"id":"DM-201","skill":"data_modeling","level_from":2,"level_to":3,"hours":8,"prerequisites":["DM-101"]},
 {"id":"AWS-201","skill":"aws","level_from":2,"level_to":3,"hours":10,"prerequisites":[]},
 {"id":"SD-301","skill":"system_design","level_from":3,"level_to":4,"hours":12,"prerequisites":["DM-201"]},
 {"id":"LEAD-201","skill":"leadership","level_from":2,"level_to":3,"hours":8,"prerequisites":[]},
 {"id":"MENTOR-101","skill":"mentoring","level_from":0,"level_to":2,"hours":4,"prerequisites":[]},
 {"id":"MENTOR-201","skill":"mentoring","level_from":2,"level_to":3,"hours":6,"prerequisites":["MENTOR-101"]},
 {"id":"STAKE-201","skill":"stakeholder_mgmt","level_from":2,"level_to":3,"hours":6,"prerequisites":[]},
 {"id":"GCP-101","skill":"gcp","level_from":0,"level_to":2,"hours":8,"prerequisites":[]},
 {"id":"GCP-201","skill":"gcp","level_from":2,"level_to":3,"hours":8,"prerequisites":["GCP-101"]},
 {"id":"BQ-101","skill":"bigquery","level_from":0,"level_to":3,"hours":10,"prerequisites":["GCP-101"]},
 {"id":"VERTEX-101","skill":"vertexai","level_from":0,"level_to":2,"hours":12,"prerequisites":["GCP-101"]},
 {"id":"TF-201","skill":"terraform","level_from":1,"level_to":2,"hours":8,"prerequisites":["GCP-101"]},
 {"id":"COMM-201","skill":"communication","level_from":3,"level_to":4,"hours":4,"prerequisites":[]},
]

(OUT/"cases.json").write_text(json.dumps(cases, indent=2), encoding="utf-8")
(OUT/"module_catalogue.json").write_text(json.dumps(modules, indent=2), encoding="utf-8")
print("wrote", len(cases), "cases and", len(modules), "modules")
