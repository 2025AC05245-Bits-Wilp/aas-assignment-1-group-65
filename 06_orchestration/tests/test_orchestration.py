"""Task 6 tests: end-to-end orchestration, failure handling, listener, lineage, drift and rollback."""
import argparse
import copy
import json
import sys
from pathlib import Path

import pytest

T6 = Path(__file__).resolve().parents[1]
REPO = T6.parent
sys.path.insert(0, str(T6 / "src"))
import drift          # noqa: E402
import lineage        # noqa: E402
import orchestrator as orch  # noqa: E402


def ns(**kw):
    base = {"run_root": None, "evidence_root": None, "fail_at": None, "transient": False}
    return argparse.Namespace(**{**base, **kw})


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("orch")
    cfg = orch.load_cfg()
    cfg["drift"]["baseline_file"] = str(tmp / "drift_baseline.json")   # absolute path: REPO / abs == abs
    cfg["retry"]["backoff_seconds"] = 0
    roots = {"run_root": str(tmp / "runs"), "evidence_root": str(tmp / "evidence")}
    first = orch.cmd_run(ns(**roots), cfg)                       # no baseline yet
    orch.cmd_baseline(argparse.Namespace(from_run=first["run_id"], **roots), cfg)
    second = orch.cmd_run(ns(**roots), cfg)                      # same inputs, with baseline
    return {"tmp": tmp, "cfg": cfg, "roots": roots, "first": first, "second": second}


def manifest(env, run_id):
    return json.loads((Path(env["roots"]["run_root"]) / run_id / "manifest.json").read_text(encoding="utf-8"))


def test_full_run_executes_every_stage_in_order(env):
    s = env["second"]
    assert s["status"] == "SUCCESS"
    for name, *_ in orch.pipeline_stages():
        assert s["stages"][name]["status"] == "SUCCESS", name
    log = (Path(env["roots"]["run_root"]) / s["run_id"] / "stage_log.jsonl").read_text(encoding="utf-8").splitlines()
    finished = [json.loads(l)["stage"] for l in log if json.loads(l)["status"] == "SUCCESS"]
    assert finished[:10] == [n for n, *_ in orch.pipeline_stages()]
    assert env["first"]["status"] == "SUCCESS_WITH_WARNINGS"        # drift monitor warns: no baseline yet


def test_quarantined_silver_record_never_reaches_feature_store(env):
    s = env["second"]
    assert s["stages"]["silver_handoff"]["metrics"] == {"admitted": ["NH-001", "PR-002", "PC-003"], "blocked": ["BAD-004"]}
    assert s["stages"]["feature_store"]["metrics"]["entities"] == ["NH-001", "PC-003", "PR-002"]
    assert len(s["stages"]["feature_store"]["metrics"]["registry_version"]) == 12


def test_listener_matches_task5_and_applies_events_in_order(env):
    run_dir = Path(env["roots"]["run_root"]) / env["second"]["run_id"]
    first_event = json.loads((run_dir / "schedule_updates/EVT-RELEASE-CRUNCH-001.json").read_text(encoding="utf-8"))
    task5 = json.loads((run_dir / "workspace/05_customised_plan/outputs/part5_demo_outputs.json").read_text(encoding="utf-8"))
    for ent, diff in first_event["diffs"].items():
        assert diff["completion_date_after"] == task5["disrupted_timelines"][ent]["completion_date"]
    m = env["second"]["stages"]["schedule_listener"]["metrics"]
    assert set(m["completion"]) == {"NH-001", "PR-002", "PC-003"}
    assert "PC-003" in m["at_risk"] and m["slippage_events"] >= 1


def test_same_inputs_give_identical_outputs(env):
    diff = lineage.diff_manifests(manifest(env, env["first"]["run_id"]), manifest(env, env["second"]["run_id"]))
    assert diff["same_fingerprint"] and diff["changed_outputs"] == [] and diff["reproducible"]
    m = manifest(env, env["second"]["run_id"])
    for key in ("dataset_version", "config_version", "code_version", "events_version",
                "feature_registry_version", "quality_rules_version", "scoring_config_version"):
        assert m["versions"][key]
    assert set(m["outputs"]["silver"]) >= {"employees", "job_descriptions", "learning_catalogue"}


def test_lineage_detects_a_changed_input():
    a = {"versions": {"fingerprint": "x"}, "detail": {"inputs": {"f.json": "1"}}, "outputs": {"plan": "p"}}
    b = copy.deepcopy(a)
    b["versions"]["fingerprint"], b["detail"]["inputs"]["f.json"] = "y", "2"
    diff = lineage.diff_manifests(a, b)
    assert diff["changed_files"] == {"inputs": ["f.json"]} and not diff["reproducible"]


def test_critical_failure_skips_downstream_and_keeps_previous_release(env):
    failed = orch.cmd_run(ns(fail_at="feature_store", **env["roots"]), env["cfg"])
    assert failed["status"] == "FAILED"
    assert failed["stages"]["feature_store"]["status"] == "FAILED"
    for name in ("plan_generation", "schedule_listener", "drift_monitor"):
        assert failed["stages"][name]["status"] == "SKIPPED"
    assert orch.read_active(env["roots"]["run_root"])["run_id"] == env["second"]["run_id"]


def test_transient_failure_is_retried(tmp_path):
    cfg = orch.load_cfg()
    cfg["retry"]["backoff_seconds"] = 0
    run = orch.Run(cfg, "test", tmp_path / "runs", tmp_path / "ev", fail_at="a", transient=True)
    orch.execute(run, [("a", lambda r: {"ok": 1}, [], True), ("b", lambda r: {}, ["a"], True)])
    assert run.results["a"]["status"] == "SUCCESS" and run.results["a"]["attempts"] == 2
    assert run.results["b"]["status"] == "SUCCESS"


def test_permanent_error_is_not_retried(tmp_path):
    cfg = orch.load_cfg()
    run = orch.Run(cfg, "test", tmp_path / "runs", tmp_path / "ev")

    def boom(r):
        raise ValueError("bad data")
    orch.execute(run, [("a", boom, [], True), ("b", lambda r: {}, ["a"], True)])
    assert run.results["a"] == {"status": "FAILED", "attempts": 1, "error": "ValueError: bad data"}
    assert run.results["b"]["status"] == "SKIPPED"


def test_admission_rules():
    links = [{"employee_id": "E1", "case_id": "C1", "journey": "onboarding"},
             {"employee_id": "E2", "case_id": "C2", "journey": "promotion"},
             {"employee_id": "E3", "case_id": "C3", "journey": "poc_shift"}]
    employees = [{"employee_id": "E1", "journey": "onboarding", "quality_status": "PASSED"},
                 {"employee_id": "E3", "journey": "onboarding", "quality_status": "PASSED"}]
    admitted, blocked = orch.admit_cases(links, employees, {"E2"})
    assert [a["case_id"] for a in admitted] == ["C1"]
    reasons = {b["case_id"]: b["reason"] for b in blocked}
    assert "quarantined" in reasons["C2"] and "journey mismatch" in reasons["C3"]


def test_invalid_events_are_rejected():
    good = json.loads((T6 / "events/samples/EVT-003_sick_leave.json").read_text(encoding="utf-8"))
    bad = json.loads((T6 / "events/samples/EVT-BAD_invalid_dates.json").read_text(encoding="utf-8"))
    assert orch.validate_event(good) == []
    assert orch.validate_event(bad) == ["start is after end"]
    assert "missing weekly_hours" in orch.validate_event({k: v for k, v in good.items() if k != "weekly_hours"})


def test_live_event_replans_without_rerunning_upstream(env):
    inbox_before = sorted(p.name for p in (REPO / env["cfg"]["schedule_listener"]["inbox"]).glob("*.json"))
    args = argparse.Namespace(event_file=str(T6 / "events/samples/EVT-003_sick_leave.json"), queue=False, **env["roots"])
    s = orch.cmd_event(args, env["cfg"])
    assert s["parent_run"] == env["second"]["run_id"]
    assert s["stages"]["feature_store"]["status"] == "REUSED"
    assert s["stages"]["schedule_listener"]["metrics"]["completion"]["PC-003"] >= env["second"]["stages"]["schedule_listener"]["metrics"]["completion"]["PC-003"]
    assert sorted(p.name for p in (REPO / env["cfg"]["schedule_listener"]["inbox"]).glob("*.json")) == inbox_before


def test_rollback_only_to_intact_successful_runs(env):
    root = env["roots"]["run_root"]
    orch.cmd_rollback(argparse.Namespace(to=env["first"]["run_id"], reason="test", run_root=root), env["cfg"])
    assert orch.read_active(root)["run_id"] == env["first"]["run_id"]
    failed = [p.name for p in Path(root).iterdir() if (p / "manifest.json").exists()
              and json.loads((p / "manifest.json").read_text(encoding="utf-8"))["status"] == "FAILED"]
    with pytest.raises(SystemExit):
        orch.cmd_rollback(argparse.Namespace(to=failed[0], reason="test", run_root=root), env["cfg"])


BASE = {"quality": {"records_checked": 64, "quarantine_rate": 0.08, "fallback_rate": 0.0},
        "jd_versions": {"JD002": "1.0"}, "promotion_bar": {"JD002": {"Mentoring": 4}},
        "uncovered_skills": ["javascript"], "feature_means": {"skill_gap_severity": 0.3},
        "schedule": {"events_processed": 0, "slippage_events": 0, "slippage_days": 0, "at_risk_cases": 1}}
THR = orch.load_cfg()["drift"]["thresholds"]


def triggers(metrics, history=()):
    return {a["trigger"] for a in drift.compare(metrics, BASE, THR, list(history))}


def test_no_alert_when_nothing_changed():
    assert triggers(copy.deepcopy(BASE)) == set()


def test_drift_triggers_fire():
    m = copy.deepcopy(BASE)
    m["quality"]["quarantine_rate"] = 0.20                  # data drift
    m["jd_versions"]["JD002"] = "1.1"                       # evolving JD
    m["promotion_bar"]["JD002"]["Mentoring"] = 5            # higher promotion bar
    m["uncovered_skills"].append("rust")                    # new tech stack
    m["feature_means"]["skill_gap_severity"] = 0.6          # feature distribution shift
    m["schedule"]["at_risk_cases"] = 3
    assert triggers(m) == {"DATA_QUALITY_DRIFT", "JD_EVOLUTION", "PROMOTION_BAR_CHANGE", "NEW_TECH_STACK",
                           "FEATURE_DISTRIBUTION_DRIFT", "DEADLINE_RISK_INCREASE"}
    assert all(a["requires_human_approval"] for a in drift.compare(m, BASE, THR, []))


def test_recurring_slippage_uses_run_history():
    m = copy.deepcopy(BASE)
    m["schedule"].update(slippage_events=1, slippage_days=3)       # below the single-run thresholds
    assert triggers(m) == set()
    assert triggers(m, [{"slippage_events": 1}]) == {"RECURRING_SCHEDULE_SLIPPAGE"}   # 2 runs in the window
