import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from plan_engine import topological_order
from schedule_engine import schedule_plan, timeline_diff


def test_topological_order_respects_dependencies():
    mods = {
        "A": {"id": "A", "prerequisites": []},
        "B": {"id": "B", "prerequisites": ["A"]},
        "C": {"id": "C", "prerequisites": ["B"]},
    }
    order = [m["id"] for m in topological_order(mods)]
    assert order.index("A") < order.index("B") < order.index("C")


def test_cycle_is_rejected():
    mods = {"A": {"id": "A", "prerequisites": ["B"]}, "B": {"id": "B", "prerequisites": ["A"]}}
    try:
        topological_order(mods)
    except ValueError:
        return
    assert False, "cycle should fail"


def test_event_recalculation_shifts_dates_and_checkpoints():
    plan = {"entity_id": "T", "plan_version": "p1", "target_deadline": None, "modules": [
        {"sequence": 1, "module_id": "A", "prerequisites": [], "estimated_hours": 8},
        {"sequence": 2, "module_id": "B", "prerequisites": ["A"], "estimated_hours": 8},
    ]}
    before = schedule_plan(plan, "2026-12-15", 6, [], "v1")
    event = {"event_id": "e1", "type": "capacity_override", "start": "2026-12-21", "end": "2027-01-03", "weekly_hours": 1.5}
    after = schedule_plan(plan, "2026-12-15", 6, [event], "v2")
    assert after["completion_date"] > before["completion_date"]
    assert after["scheduled_modules"][1]["start_date"] > after["scheduled_modules"][0]["end_date"]
    assert timeline_diff(before, after)["changed_module_count"] == 2


def test_generated_outputs_cover_three_valid_tracks_and_quarantine_bad_case():
    p = ROOT / "outputs/part5_demo_outputs.json"
    if not p.exists():
        import subprocess
        subprocess.run([sys.executable, str(ROOT / "src/run_part5.py")], check=True)
    data = json.loads(p.read_text(encoding="utf-8"))
    assert set(data["plans"]) == {"NH-001", "PR-002", "PC-003"}
    assert any(x["entity_id"] == "BAD-004" for x in data["quarantined_cases"])
    for plan in data["plans"].values():
        assert all(m["evaluation"]["pass_threshold_percent"] == 80 for m in plan["modules"])
        assert all(m["evaluation"]["reviewer"] for m in plan["modules"])


def test_dependent_module_waits_for_prerequisite_checkpoint():
    plan = {"entity_id": "T", "plan_version": "p1", "target_deadline": None, "modules": [
        {"sequence": 1, "module_id": "A", "prerequisites": [], "estimated_hours": 6},
        {"sequence": 2, "module_id": "B", "prerequisites": ["A"], "estimated_hours": 6},
    ]}
    tl = schedule_plan(plan, "2026-12-15", 6)
    a, b = tl["scheduled_modules"]
    assert b["start_date"] > a["evaluation_checkpoint"]


def test_most_restrictive_capacity_signal_wins():
    plan = {"entity_id": "T", "plan_version": "p1", "target_deadline": None, "modules": [
        {"sequence": 1, "module_id": "A", "prerequisites": [], "estimated_hours": 6}]}
    leave = {"type": "capacity_override", "start": "2026-12-15", "end": "2026-12-31", "weekly_hours": 0}
    crunch = {"type": "capacity_override", "start": "2026-12-15", "end": "2026-12-31", "weekly_hours": 1.5}
    a = schedule_plan(plan, "2026-12-15", 6, [leave, crunch])
    b = schedule_plan(plan, "2026-12-15", 6, [crunch, leave])
    assert a["scheduled_modules"][0]["start_date"] >= "2027-01-01" and a == {**b, "events_applied": a["events_applied"]}


def test_baseline_respects_known_release_crunch():
    import subprocess
    subprocess.run([sys.executable, str(ROOT / "src/run_part5.py")], check=True, capture_output=True)
    data = json.loads((ROOT / "outputs/part5_demo_outputs.json").read_text(encoding="utf-8"))
    known = [e for e in data["baseline_timelines"]["NH-001"]["events_applied"] if e["event_id"].startswith("KNOWN-RELEASE")]
    assert known and known[0]["weekly_hours"] == 1.5


def test_at_risk_timeline_requires_human_action():
    p = ROOT / "outputs/part5_demo_outputs.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    for tl in list(data["baseline_timelines"].values()) + list(data["disrupted_timelines"].values()):
        if tl["deadline_status"] == "AT_RISK":
            assert tl["deadline_shortfall_days"] > 0 and "No automatic change" in tl["action_required"]
