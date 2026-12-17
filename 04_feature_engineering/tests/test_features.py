import json, pathlib, sys, copy
import pytest, yaml
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from feature_logic import compute_features
from feature_store import FeatureStore, LeakageError
from precheck import validate
import fairness_checks as fc

CASES = {c["entity_id"]: c for c in json.load(open(ROOT / "data/cases.json", encoding="utf-8"))}
CAT = json.load(open(ROOT / "data/module_catalogue.json", encoding="utf-8"))
CFG = yaml.safe_load(open(ROOT / "config/scoring_config.yaml", encoding="utf-8"))


def test_malformed_record_quarantined_and_valid_pass():
    assert validate(CASES["NH-001"]) == [] and validate(CASES["PR-002"]) == [] and validate(CASES["PC-003"]) == []
    errs = validate(CASES["BAD-004"])
    assert {"MISSING_JD_VERSION", "MISSING_SCHEDULE_FEED", "CONTRADICTORY_INTERVIEW_FEEDBACK", "PII_DETECTED:PAN"} <= set(errs)


def test_future_appraisal_and_calendar_event_are_ignored():
    pr = compute_features(CASES["PR-002"], CAT, CFG)
    assert pr.audit["dropped_future_records"]["appraisals"] == 1 and pr.source_max_ts <= pr.as_of
    nh = compute_features(CASES["NH-001"], CAT, CFG)
    assert nh.audit["dropped_future_records"]["calendar"] == 1


def test_release_crunch_cuts_hours_6_to_1_5():
    v = compute_features(CASES["NH-001"], CAT, CFG).values
    assert v["weekly_available_learning_hours"] == 6.0 and v["min_learning_hours_4w"] == 1.5


def test_prereq_order_depth():
    assert compute_features(CASES["PC-003"], CAT, CFG).values["prereq_chain_depth"] == 2   # GCP-101 -> BQ/VERTEX/TF


def test_same_logic_gives_same_values_twice():          # determinism => no batch/online divergence
    a = compute_features(CASES["PC-003"], CAT, CFG).values
    b = compute_features(copy.deepcopy(CASES["PC-003"]), CAT, CFG).values
    assert a == b


@pytest.mark.parametrize("eid", ["NH-001", "PR-002", "PC-003"])
def test_fitment_invariant_to_leave_and_shift(eid):
    assert fc.counterfactual_invariance(CASES[eid], CAT, CFG)["pass"]


def test_cohort_parity():
    r = fc.cohort_parity()
    assert r["naive_parity_ratio"] < 0.9 and 0.95 <= r["normalised_parity_ratio"] <= 1.05


def test_point_in_time_and_label_guard():
    fs = FeatureStore()
    fs.register(ROOT / "config/feature_definitions.yaml", ROOT / "config/scoring_config.yaml")
    pr = CASES["PR-002"]
    fs.write_features(compute_features(pr, CAT, CFG, as_of="2026-06-30"), "t")
    fs.write_features(compute_features(pr, CAT, CFG, as_of="2026-12-14"), "t")
    assert fs.get_historical_features("PR-002", "2026-07-01")["appraisal_strength"] == 0.76
    assert fs.get_historical_features("PR-002", "2026-06-01") == {}
    with pytest.raises(LeakageError):
        fs.write_features(type("R", (), {"entity_id": "x", "values": {"poc_outcome": 1}, "as_of": "2026-12-14", "source_max_ts": "2026-12-01"})(), "t")
