"""Fairness safeguards: counterfactual invariance + cohort parity across shift pattern and leave."""
import copy, random, statistics as st
from feature_logic import compute_features

CAPACITY_FEATURES = {"weekly_available_learning_hours", "avg_learning_hours_4w", "min_learning_hours_4w",
                     "high_load_days_next_8w", "days_to_next_high_load", "deadline_pressure_ratio"}


def counterfactual_invariance(rec, catalogue, cfg):
    """Add 3 weeks of approved leave and switch to rotational shift: fitment/gap features must NOT change."""
    base = compute_features(rec, catalogue, cfg).values
    cf = copy.deepcopy(rec)
    cf["schedule"]["leave"].append({"ts": "2026-12-01", "start": "2026-12-14", "end": "2027-01-01"})
    cf["schedule"]["shift_pattern"], cf["schedule"]["shift_duty_hours"] = "rotational", 8
    alt = compute_features(cf, catalogue, cfg).values
    changed_fitment = [k for k in base if k in alt and k not in CAPACITY_FEATURES and base[k] != alt[k]]
    changed_capacity = [k for k in base if k in alt and k in CAPACITY_FEATURES and base[k] != alt[k]]
    return {"entity": rec["entity_id"], "fitment_features_changed": changed_fitment,
            "capacity_features_changed(expected)": changed_capacity, "pass": not changed_fitment}


def cohort_parity(n=400, seed=7):
    """Synthetic cohort with identical delivery ability but different leave / shift exposure.
    Naive velocity (points / calendar days) penalises absence; normalised velocity (points / available days) does not."""
    rnd = random.Random(seed)
    rows = []
    for _ in range(n):
        group = rnd.choice(["day_shift", "rotational_shift"])
        leave = rnd.randint(0, 6) if group == "day_shift" else rnd.randint(6, 18)     # more leave/off-days in rotational group
        working = 63
        avail = working - leave
        rate = rnd.gauss(2.4, 0.2)                    # same true points/available-day in both groups
        pts = rate * avail
        rows.append((group, pts / working, pts / avail))
    out = {}
    for g in ("day_shift", "rotational_shift"):
        sub = [r for r in rows if r[0] == g]
        out[g] = {"n": len(sub), "naive_velocity_mean": round(st.mean(r[1] for r in sub), 3),
                  "normalised_velocity_mean": round(st.mean(r[2] for r in sub), 3)}
    a, b = out["day_shift"], out["rotational_shift"]
    out["naive_parity_ratio"] = round(b["naive_velocity_mean"] / a["naive_velocity_mean"], 3)
    out["normalised_parity_ratio"] = round(b["normalised_velocity_mean"] / a["normalised_velocity_mean"], 3)
    out["pass(0.95<=normalised_ratio<=1.05)"] = 0.95 <= out["normalised_parity_ratio"] <= 1.05
    return out
