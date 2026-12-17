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
    data = json.loads(p.read_text())
    assert set(data["plans"]) == {"NH-001", "PR-002", "PC-003"}
    assert any(x["entity_id"] == "BAD-004" for x in data["quarantined_cases"])
    for plan in data["plans"].values():
        assert all(m["evaluation"]["pass_threshold_percent"] == 80 for m in plan["modules"])
        assert all(m["evaluation"]["reviewer"] for m in plan["modules"])
