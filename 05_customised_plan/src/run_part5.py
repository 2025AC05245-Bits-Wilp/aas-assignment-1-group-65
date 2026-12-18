"""Run Part 5 on the Task-4 synthetic cases; writes plans, timelines, diffs and demo report."""
import json, pathlib, sys
from datetime import date
import yaml
HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
T4 = ROOT.parent / "04_feature_engineering"   # single source of Task-4 code, data and config
sys.path.insert(0, str(T4 / "src"))
sys.path.insert(0, str(HERE))
from feature_logic import compute_features
from precheck import validate
from plan_engine import build_plan
from schedule_engine import schedule_plan, timeline_diff

OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)
EVENT_FILE = ROOT / "events/schedule_change_event.json"
START_DATE = "2026-12-15"


def known_capacity_signals(rec, cfg):
    """What is already known at the feature as_of date: high-load calendar events and approved leave.
    Same leakage rule as Task 4: only records with ts <= as_of are used."""
    as_of = date.fromisoformat(rec["as_of"][:10])
    sched = rec.get("schedule") or {}
    cap = cfg["capacity"]
    crunch_hours = cap["weekly_learning_cap_hours"] * cap["high_load_factor_floor"]
    signals = []
    for e in sched.get("calendar") or []:
        if e["type"] in cfg["high_load_event_types"] and date.fromisoformat(e["ts"][:10]) <= as_of:
            signals.append({"event_id": f"KNOWN-{e['type'].upper()}-{e['start']}", "type": "capacity_override",
                            "start": e["start"], "end": e["end"], "weekly_hours": crunch_hours,
                            "source": "known calendar (Task-4 input)"})
    for lv in sched.get("leave") or []:
        if date.fromisoformat(lv["ts"][:10]) <= as_of:
            signals.append({"event_id": f"KNOWN-LEAVE-{lv['start']}", "type": "capacity_override",
                            "start": lv["start"], "end": lv["end"], "weekly_hours": 0.0,
                            "source": "approved leave (Task-4 input)"})
    return signals


def main():
    cases = json.loads((T4 / "data/cases.json").read_text(encoding="utf-8"))
    catalogue = json.loads((T4 / "data/module_catalogue.json").read_text(encoding="utf-8"))
    cfg = yaml.safe_load((T4 / "config/scoring_config.yaml").read_text(encoding="utf-8"))
    event = json.loads(EVENT_FILE.read_text(encoding="utf-8"))
    plans, timelines, disrupted, diffs, quarantined = {}, {}, {}, {}, []
    for rec in cases:
        errors = validate(rec)
        if errors:
            quarantined.append({"entity_id": rec["entity_id"], "reasons": errors})
            continue
        features = compute_features(rec, catalogue, cfg)
        plan = build_plan(rec, features, catalogue)
        base_hours = min(float(cfg["capacity"]["weekly_learning_cap_hours"]), float(rec["schedule"].get("protected_weekly_hours", cfg["capacity"]["weekly_learning_cap_hours"])))
        known = known_capacity_signals(rec, cfg)
        baseline = schedule_plan(plan, START_DATE, base_hours, known, "timeline-1.0")
        revised = schedule_plan(plan, START_DATE, base_hours, known + [rec.get("schedule_change",event)], "timeline-2.0")
        plans[rec["entity_id"]] = plan
        timelines[rec["entity_id"]] = baseline
        disrupted[rec["entity_id"]] = revised
        diffs[rec["entity_id"]] = timeline_diff(baseline, revised)
    report = {
        "part": "5 - Customised Plan, Evaluation Criteria & Dynamic Schedule Engine",
        "implementation_version": "part5-1.1.0", "generated_at": "2026-12-17",
        "event": event,
        "generation_policy": {
            "module_selection": "Task-4 required_modules gap coverage and unmet prerequisite closure",
            "ordering": "stable topological sort; prerequisites before dependent modules",
            "evaluation": "validated rubric ID/version, practical task, weighted criteria, pass threshold and reviewer (standalone fixtures use templates)",
            "scheduling": ("sequential dependency-safe schedule; a dependent module starts only after its prerequisite's "
                           "evaluation checkpoint; weekly capacity spread across weekdays; baseline already respects known "
                           "high-load calendar events and approved leave; the most restrictive capacity signal wins"),
            "human_control": "SME/manager review and sign-off required; no automated promotion/probation decision"
        },
        "plans": plans, "baseline_timelines": timelines,
        "disrupted_timelines": disrupted, "timeline_diffs": diffs,
        "quarantined_cases": quarantined,
    }
    (OUT / "part5_demo_outputs.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    summary = []
    for entity, plan in plans.items():
        b, a = timelines[entity], disrupted[entity]
        summary.append({
            "entity_id": entity, "track": plan["track"], "modules": len(plan["modules"]),
            "learning_hours": plan["total_learning_hours"],
            "baseline_completion": b["completion_date"], "disrupted_completion": a["completion_date"],
            "baseline_deadline_status": b["deadline_status"], "disrupted_deadline_status": a["deadline_status"],
            "changed_modules": diffs[entity]["changed_module_count"]
        })
    (OUT / "part5_comparison.csv").write_text(
        "entity_id,track,modules,learning_hours,baseline_completion,disrupted_completion,baseline_deadline_status,disrupted_deadline_status,changed_modules\n" +
        "".join(",".join(str(row[k]) for k in row) + "\n" for row in summary), encoding="utf-8")
    print(json.dumps({"summary": summary, "quarantined": quarantined,
                      "outputs": ["outputs/part5_demo_outputs.json", "outputs/part5_comparison.csv"]}, indent=2))


if __name__ == "__main__":
    main()
