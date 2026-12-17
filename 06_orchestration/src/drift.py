"""Task 6 - monitoring and continual-learning triggers for data and concept drift.

collect_metrics() reads one run's outputs (Silver, quality report, Task-4 features, listener results).
compare() checks them against an approved baseline and the recent run history and returns alerts.
Every alert names the drift type, the evidence, the re-run / retraining it triggers and the human owner.
Nothing is changed automatically: alerts open a review, humans approve any rule, catalogue or plan change.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

NON_FEATURE_COLUMNS = {"entity_id", "track", "as_of"}


def _silver(silver_dir: Path, table: str):
    import pandas as pd
    p = silver_dir / f"{table}.parquet"
    return pd.read_parquet(p) if p.exists() else None


def _json_col(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _requirements(required) -> dict:
    """JD required skills as {skill: level}; accepts {"Python": 3} or [{"skill": "python", "level": 3}]."""
    value = _json_col(required) or {}
    if isinstance(value, dict):
        return {str(k): v for k, v in value.items()}
    out = {}
    for item in value:
        if isinstance(item, dict):
            out[str(item.get("skill"))] = item.get("level")
        else:
            out[str(item)] = None
    return out


def collect_metrics(quality: dict, silver_dir: Path, feature_csv: Path, listener: dict) -> dict:
    checked = max(int(quality.get("records_checked", 0)), 1)
    metrics = {
        "quality": {
            "records_checked": quality.get("records_checked", 0),
            "quarantine_rate": round(quality.get("quarantined", 0) / checked, 4),
            "fallback_rate": round(quality.get("passed_with_fallback", 0) / checked, 4),
        },
        "jd_versions": {}, "promotion_bar": {}, "uncovered_skills": [], "feature_means": {},
        "schedule": {k: listener.get(k, 0) for k in ("events_processed", "slippage_events", "slippage_days",
                                                     "at_risk_cases")},
    }

    jds = _silver(silver_dir, "job_descriptions")
    employees = _silver(silver_dir, "employees")
    catalogue = _silver(silver_dir, "learning_catalogue")
    if jds is not None:
        # Evolving JDs: the approved (latest passed) version of each JD.
        for jd_id, group in jds.groupby("jd_id"):
            versions = sorted(group["version"].astype(str), key=lambda v: [int(x) if x.isdigit() else x for x in v.split(".")])
            metrics["jd_versions"][str(jd_id)] = versions[-1]
        required = set()
        for value in jds["required_skills"]:
            required |= {k.strip().lower() for k in _requirements(value)}
        covered = set(catalogue["skill"].astype(str).str.lower()) if catalogue is not None else set()
        # New tech stacks: skills a JD now asks for that no learning module covers.
        metrics["uncovered_skills"] = sorted(required - covered)
        if employees is not None:
            # Promotion bar: required skill levels of every promotion target JD.
            for _, emp in employees[employees["journey"] == "promotion"].iterrows():
                target = jds[jds["jd_id"] == emp["jd_id"]]
                if len(target):
                    metrics["promotion_bar"][str(emp["jd_id"])] = _requirements(target.iloc[-1]["required_skills"])

    if feature_csv.exists():
        sums, counts = {}, {}
        with feature_csv.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                for k, v in row.items():
                    if k in NON_FEATURE_COLUMNS or v in ("", None):
                        continue
                    sums[k] = sums.get(k, 0.0) + float(v)
                    counts[k] = counts.get(k, 0) + 1
        metrics["feature_means"] = {k: round(sums[k] / counts[k], 4) for k in sorted(sums)}
    return metrics


def _alert(trigger, drift_type, evidence, action, owner, retrigger):
    return {"trigger": trigger, "drift_type": drift_type, "evidence": evidence,
            "recommended_action": action, "owner": owner, "re_run_scope": retrigger,
            "requires_human_approval": True}


def compare(metrics: dict, baseline: dict | None, thresholds: dict, history: list) -> list:
    """history: schedule metrics of earlier runs (oldest first), used for the recurring-slippage trigger."""
    alerts = []
    sched = metrics["schedule"]
    slipped = (sched["slippage_events"] >= thresholds["slippage_events_per_run"]
               or sched["slippage_days"] >= thresholds["slippage_days_per_run"])
    recent = [h for h in history if h.get("slippage_events", 0) > 0] + ([sched] if sched["slippage_events"] else [])
    if slipped or len(recent) >= thresholds["recurring_slippage_runs"]:
        alerts.append(_alert(
            "RECURRING_SCHEDULE_SLIPPAGE", "operational / concept drift",
            {"slippage_events": sched["slippage_events"], "slippage_days": sched["slippage_days"],
             "runs_with_slippage_in_window": len(recent)},
            "Recalibrate the weekly learning-capacity assumption for affected teams; manager confirms protected time.",
            "Reporting manager + L&D partner", ["feature_store (capacity features)", "plan_generation", "schedule_listener"]))

    if baseline is None:
        return alerts

    q, bq = metrics["quality"], baseline["quality"]
    for key, thr in (("quarantine_rate", "quarantine_rate_abs_change"), ("fallback_rate", "fallback_rate_abs_change")):
        if abs(q[key] - bq[key]) > thresholds[thr]:
            alerts.append(_alert(
                "DATA_QUALITY_DRIFT", "data drift", {"metric": key, "baseline": bq[key], "current": q[key]},
                "Inspect the quarantine report and the source feed; fix the feed or approve a quality-rule change.",
                "Data steward", ["ingestion", "quality_gates"]))

    changed_jds = {j: [baseline["jd_versions"].get(j), v] for j, v in metrics["jd_versions"].items()
                   if baseline["jd_versions"].get(j) != v}
    if changed_jds:
        alerts.append(_alert(
            "JD_EVOLUTION", "concept drift", {"changed_jds": changed_jds},
            "Re-run skill extraction and reconciliation; L&D partner reviews the plans of employees on these JDs.",
            "L&D partner + hiring manager", ["skill_extraction", "reconciliation", "feature_store", "plan_generation"]))

    if metrics["promotion_bar"] != baseline["promotion_bar"]:
        alerts.append(_alert(
            "PROMOTION_BAR_CHANGE", "concept drift",
            {"baseline": baseline["promotion_bar"], "current": metrics["promotion_bar"]},
            "Recompute promotion-readiness features; SME panel re-validates rubrics. No promotion decision is changed automatically.",
            "Target-role SME panel", ["feature_store", "plan_generation"]))

    new_stack = sorted(set(metrics["uncovered_skills"]) - set(baseline["uncovered_skills"]))
    if new_stack:
        alerts.append(_alert(
            "NEW_TECH_STACK", "concept drift", {"skills_without_a_module": new_stack},
            "Add learning modules and evaluation rubrics for these skills before plans are generated for them.",
            "L&D partner + PoC lead", ["learning catalogue", "feature_store", "plan_generation"]))

    shifted = {}
    for k, v in metrics["feature_means"].items():
        base = baseline["feature_means"].get(k)
        if base is None:
            shifted[k] = {"baseline": None, "current": v}
        elif abs(v - base) > thresholds["feature_mean_rel_change"] * max(abs(base), 1e-6):
            shifted[k] = {"baseline": base, "current": v}
    if shifted:
        alerts.append(_alert(
            "FEATURE_DISTRIBUTION_DRIFT", "data drift", {"features": shifted},
            "Re-check feature definitions and the skew / leakage proofs, then back-test before approving a new registry version.",
            "ML / data engineer", ["feature_store"]))

    if sched["at_risk_cases"] > baseline["schedule"].get("at_risk_cases", 0):
        alerts.append(_alert(
            "DEADLINE_RISK_INCREASE", "operational",
            {"baseline_at_risk": baseline["schedule"].get("at_risk_cases", 0), "current_at_risk": sched["at_risk_cases"]},
            "Escalate the at-risk cases to the manager / PoC lead (more protected time, less scope or a new deadline).",
            "Reporting manager / PoC lead", ["schedule_listener"]))
    return alerts
