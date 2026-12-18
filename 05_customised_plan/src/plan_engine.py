"""Part 5: customised, prerequisite-aware learning plan and evaluation mapping.
Consumes Task-4 feature outputs and the shared module catalogue.
"""
from __future__ import annotations
from collections import defaultdict, deque
import hashlib, json

REVIEWERS = {
    "onboarding": "Assigned Data Engineering SME; reporting manager approves sign-off",
    "promotion": "Target-role SME panel; reporting manager validates evidence",
    "poc_shift": "GCP/Vertex AI PoC technical lead; project manager accepts demo",
}

EVALUATIONS = {
    "python": ("Implement a tested Python component for the module skill; submit code, tests and a short design note.", 80),
    "sql": ("Write and optimise SQL queries against a sample dataset; submit query plan and validation results.", 80),
    "airflow": ("Build and run a parameterised DAG with retries, dependencies and failure alerts.", 80),
    "data_modeling": ("Produce an ER/data model and justify keys, grain, constraints and trade-offs.", 80),
    "aws": ("Deploy a small secure data workflow on AWS and demonstrate IAM and monitoring controls.", 80),
    "system_design": ("Submit a system-design proposal covering scale, reliability, data flow, trade-offs and failure modes.", 80),
    "leadership": ("Lead a scoped delivery exercise; submit a decision log, delegation plan and retrospective.", 80),
    "mentoring": ("Conduct a recorded/observed mentoring session and submit a development plan for the mentee.", 80),
    "stakeholder_mgmt": ("Present a stakeholder update, manage a change request and submit a decision/action log.", 80),
    "gcp": ("Configure a GCP project and deploy a secure starter workload; demonstrate IAM and cost controls.", 80),
    "bigquery": ("Build a BigQuery dataset and reproducible analytical query; demonstrate partitioning and validation.", 80),
    "vertexai": ("Deliver a working Vertex AI feature PoC demo with evaluation results and limitations.", 80),
    "terraform": ("Provision the required cloud resources using reusable Terraform; submit plan/apply evidence.", 80),
    "communication": ("Present a technical walkthrough and produce concise operational documentation.", 80),
}


def topological_order(selected: dict) -> list[dict]:
    """Stable Kahn topological sort; raises on missing prerequisites/cycles."""
    indegree = {mid: 0 for mid in selected}
    children = defaultdict(list)
    for mid, module in selected.items():
        for parent in module.get("prerequisites", []):
            if parent in selected:
                indegree[mid] += 1
                children[parent].append(mid)
    ready = deque(sorted(mid for mid, deg in indegree.items() if deg == 0))
    ordered = []
    while ready:
        mid = ready.popleft()
        ordered.append(selected[mid])
        for child in sorted(children[mid]):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if len(ordered) != len(selected):
        raise ValueError("Prerequisite graph contains a cycle")
    return ordered


def build_plan(record: dict, feature_result, catalogue: list) -> dict:
    by_id = {m["id"]: m for m in catalogue}
    selected_ids = feature_result.audit["required_modules"]
    selected = {mid: by_id[mid] for mid in selected_ids}
    ordered = topological_order(selected)
    modules = []
    for index, mod in enumerate(ordered, 1):
        task, threshold = EVALUATIONS.get(mod["skill"], (f"Complete a practical {mod['skill']} task and submit evidence.", 80))
        rubric = mod.get("rubric")
        modules.append({
            "sequence": index, "module_id": mod["id"], "skill": mod["skill"],
            "target_level": mod["level_to"], "estimated_hours": mod["hours"],
            "prerequisites": [p for p in mod.get("prerequisites", []) if p in selected],
            "evaluation": {
                "deliverable": rubric["practical_task"] if rubric else task,
                "rubric": [{"criterion": k, "weight": v} for k,v in rubric["criteria"].items()] if rubric else [
                    {"criterion": "Technical correctness and completeness", "weight": 40},
                    {"criterion": "Practical execution and reproducibility", "weight": 25},
                    {"criterion": "Quality, security and best practices", "weight": 20},
                    {"criterion": "Explanation and evidence", "weight": 15},
                ],
                "pass_threshold_percent": rubric["pass_threshold"] if rubric else threshold,
                "rubric_id": rubric["rubric_id"] if rubric else None,
                "rubric_version": rubric["version"] if rubric else None,
                "reviewer": rubric["reviewer_role"] if rubric else REVIEWERS[record["track"]],
                "sign_off_required": True,
            }
        })
    deadline = record.get("brief", {}).get("deadline") if record["track"] == "poc_shift" else None
    plan = {
        "entity_id": record["entity_id"], "case_id": record["case_id"], "track": record["track"],
        "as_of": feature_result.as_of, "plan_version": "plan-1.0.0",
        "generation_basis": "Task-4 point-in-time features + required_modules + module catalogue",
        "features_used": {k: feature_result.values[k] for k in (
            "skill_gap_severity", "skill_gap_count", "required_learning_hours",
            "weekly_available_learning_hours", "prereq_chain_depth") if k in feature_result.values},
        "target_deadline": deadline, "total_learning_hours": sum(m["estimated_hours"] for m in modules),
        "modules": modules, "approval_status": "PENDING_REVIEW",
        "uncovered_skills": feature_result.audit.get("uncovered_skills", []),
        "source_refs": record.get("source_refs", {}),
        "requirement_candidates": record.get("requirement_candidates", []),
    }
    plan["plan_version"] = "plan-" + hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest()[:12]
    return plan
