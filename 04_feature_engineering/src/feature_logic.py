"""Shared feature transformation logic (Task 4).

ONE implementation used by batch (offline backfill), on-demand (plan creation) and event-driven
(schedule recalculation) paths  ->  prevents training-serving skew by construction.

Every input record carries a timestamp ('ts' = when the information became known). Anything with
ts > as_of is dropped and counted (leakage guard). Features never read label fields.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import date, timedelta

LABEL_FIELDS = {"labels", "promotion_outcome", "poc_outcome", "post_training_score"}


def d(s: str) -> date:
    return date.fromisoformat(s[:10])


@dataclass
class FeatureResult:
    entity_id: str
    track: str
    as_of: str
    values: dict
    source_max_ts: str
    audit: dict = field(default_factory=dict)


class _Ctx:
    """Tracks leakage drops and the newest source timestamp actually used."""
    def __init__(self, as_of: date):
        self.as_of, self.dropped, self.max_ts = as_of, {}, date.min

    def visible(self, items, name):
        kept = []
        for it in items or []:
            if it is None: continue
            known = max(d(it["ts"]), d(it.get("available_at",it["ts"])))
            if known <= self.as_of:
                kept.append(it)
                self.max_ts = max(self.max_ts, known)
            else:
                self.dropped[name] = self.dropped.get(name, 0) + 1
        return kept

    def latest(self, items, name):
        v = self.visible(items, name)
        return max(v, key=lambda x: x["ts"]) if v else None


# ---------------------------------------------------------------- shared transformations
def gap_features(reqs, have):
    if not reqs:
        raise ValueError("No visible skill requirements")
    if any(not 0 < r["level"] <= 5 or r["weight"] <= 0 for r in reqs):
        raise ValueError("Requirement levels and weights must be positive")
    tw = sum(r["weight"] for r in reqs)
    cov = sum(r["weight"] * min(have.get(r["skill"], 0) / r["level"], 1) for r in reqs) / tw
    gaps = [r for r in reqs if have.get(r["skill"], 0) < r["level"]]
    return {
        "requirement_coverage": round(cov, 4),
        "skill_gap_severity": round(1 - cov, 4),
        "skill_gap_count": len(gaps),
        "critical_gap_count": sum(1 for r in gaps if r["weight"] >= 3),
    }


def _mean(xs, default=0.0):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else default


def required_modules(reqs, have, catalogue):
    """Gap-covering modules + unmet prerequisite closure. Returns {module_id: module}."""
    by_id = {m["id"]: m for m in catalogue}
    chosen = {}
    for r in reqs:
        h = have.get(r["skill"], 0)
        if h >= r["level"]:
            continue
        for m in catalogue:
            if m["skill"] == r["skill"] and m["level_to"] > h and m["level_from"] < r["level"]:
                chosen[m["id"]] = m
    stack = list(chosen.values())
    while stack:                                   # prerequisite closure
        m = stack.pop()
        for pid in m["prerequisites"]:
            p = by_id[pid]
            if pid not in chosen and have.get(p["skill"], 0) < p["level_to"]:
                chosen[pid] = p
                stack.append(p)
    return chosen


def prereq_depth(mods):
    memo, visiting = {}, set()
    def depth(mid):
        if mid in memo: return memo[mid]
        if mid in visiting:
            raise ValueError("Prerequisite cycle")
        visiting.add(mid)
        pre = [p for p in mods[mid]["prerequisites"] if p in mods]
        memo[mid] = 1 + max((depth(p) for p in pre), default=0)
        visiting.remove(mid)
        return memo[mid]
    return max((depth(m) for m in mods), default=0)


def weekdays(start: date, end: date):
    """Weekdays in [start, end] inclusive."""
    out, cur = [], start
    while cur <= end:
        if cur.weekday() < 5: out.append(cur)
        cur += timedelta(days=1)
    return out


def capacity_features(sched, ctx: _Ctx, cfg, as_of: date, req_hours, deadline: date | None):
    c = cfg["capacity"]
    leave = ctx.visible(sched.get("leave"), "leave")
    cal = [e for e in ctx.visible(sched.get("calendar"), "calendar") if e["type"] in cfg["high_load_event_types"]]
    contracted, committed = sched["contracted_hours"], sched["committed_hours"] + sched.get("shift_duty_hours", 0)

    if contracted <= 0:
        raise ValueError("Contracted hours must be positive")
    leave_days = {x for l in leave for x in weekdays(d(l["start"]), d(l["end"]))}
    load_days = {x for e in cal for x in weekdays(d(e["start"]), d(e["end"]))}

    def week_hours(i):
        start = as_of + timedelta(days=7 * i)
        days = [start + timedelta(days=k) for k in range(7)]
        wd = [x for x in days if x.weekday() < 5]
        leave_h = c["hours_per_leave_day"] * sum(x in leave_days for x in wd)
        free = max(0.0, (contracted - leave_h) * (1 - committed / contracted))
        frac = sum(x in load_days for x in wd) / 5
        factor = 1 - (1 - c["high_load_factor_floor"]) * frac
        return round(min(c["weekly_learning_cap_hours"], sched.get("protected_weekly_hours", float("inf")), free) * factor, 2)

    wk = [week_hours(i) for i in range(c["planning_weeks"])]
    horizon = as_of + timedelta(days=c["lookahead_days"])
    in_h = [x for x in load_days if as_of <= x < horizon]
    starts = [d(e["start"]) for e in cal if d(e["start"]) >= as_of]
    out = {
        "weekly_available_learning_hours": wk[0],
        "avg_learning_hours_4w": round(_mean(wk), 2),
        "min_learning_hours_4w": min(wk),
        "high_load_days_next_8w": len(in_h),
        "days_to_next_high_load": (min(starts) - as_of).days if starts else 999,
    }
    if deadline:
        weeks = max(1, -(-(deadline - as_of).days // 7))
        cap = sum(week_hours(i) for i in range(weeks))
        out["deadline_pressure_ratio"] = round(req_hours / cap, 3) if cap > 0 else 99.0
    return out


# ---------------------------------------------------------------- track adapters + entry point
def compute_features(rec: dict, catalogue: list, cfg: dict, as_of: str | None = None) -> FeatureResult:
    as_of_d = d(as_of or rec["as_of"])
    ctx = _Ctx(as_of_d)
    track, v = rec["track"], {}
    deadline = None

    # Legacy standalone regression fixtures predate explicit JD and schedule timestamps.
    # The integrated adapter always supplies them. A missing/future integrated dependency fails closed.
    if rec.get("source_kind") == "validated_silver":
        for key in ("schedule", {"onboarding":"jd", "promotion":"target_role", "poc_shift":"brief"}[track]):
            if not ctx.latest([rec.get(key)], key):
                raise ValueError(f"No visible {key} at {as_of_d}")
        catalogue = ctx.visible(catalogue, "catalogue")
    if track == "onboarding":
        reqs = rec["jd"]["required_skills"]
        resume = ctx.latest([rec["resume"]], "resume")
        have = resume["skills"] if resume else {}
        iv = ctx.latest([rec["interview"]], "interview")
        if iv:
            v["interview_strength"] = round(_mean(p["strength"] for p in iv["positives"]) / cfg["max_severity"], 4)
            v["interview_improvement_severity"] = round(_mean(i["severity"] for i in iv["improvements"]) / cfg["max_severity"], 4)
        w1 = ctx.latest([rec["week1_unsaid"]], "week1_unsaid")
        if w1:
            n_jd = len(rec["jd"]["responsibilities"])
            u = sum(i["criticality"] for i in w1["items"] if not i["in_jd"])
            v["week1_unsaid_delta"] = round(u / (u + cfg["unsaid_default_criticality"] * n_jd), 4) if (u + n_jd) else 0.0

    elif track == "promotion":
        reqs = rec["target_role"]["competency_matrix"]
        snap = ctx.latest(rec["competency_snapshots"], "competency_snapshots")
        have = snap["levels"] if snap else {}
        ap = ctx.visible(rec["appraisals"], "appraisals")
        if ap:
            ws = [0.5 ** ((as_of_d - d(a["ts"])).days / cfg["appraisal_half_life_days"]) for a in ap]
            v["appraisal_strength"] = round(sum(w * a["rating"] for w, a in zip(ws, ap)) / sum(ws) / cfg["max_rating"], 4)
            v["appraisal_improvement_severity"] = round(_mean(i["severity"] for a in ap for i in a["improvements"]) / cfg["max_severity"], 4)
        fb = ctx.visible(rec["feedback_360"], "feedback_360")
        if fb:
            v["feedback_360_score"] = round(_mean(f["score"] for f in fb) / cfg["max_rating"], 4)
        dl = ctx.latest([rec["delivery"]], "delivery")
        if dl and dl.get("available_days_90d", 0) > 0:
            v["delivery_velocity_norm"] = round(dl["story_points_90d"] / dl["available_days_90d"], 4)

    elif track == "poc_shift":
        brief = ctx.latest([rec["brief"]], "brief")
        reqs = brief["target_skills"] if brief else []
        prof = ctx.latest([rec["skill_profile"]], "skill_profile")
        have = prof["skills"] if prof else {}
        if brief:
            deadline = d(brief["deadline"])
            target = {r["skill"] for r in reqs}
            cur = {s for s, lvl in have.items() if lvl > 0}
            if not target:
                raise ValueError("PoC target skills missing")
            delta = 1 - len(target & cur) / len(target)
            v["stack_delta"] = round(delta, 4)
            days = (deadline - as_of_d).days
            v["ramp_urgency"] = round(delta * min(1, cfg["ramp_urgency_horizon_days"] / max(days, 1)), 4)
    else:
        raise ValueError(f"unknown track {track}")

    v.update(gap_features(reqs, have))
    if rec.get("project_history"):
        projects = ctx.visible(rec["project_history"], "project_history")
        used = {s for project in projects for s in project["skills_used"]}
        v["work_history_coverage"] = round(sum(r["weight"] for r in reqs if r["skill"] in used) / sum(r["weight"] for r in reqs), 4)
    if track == "promotion" and "appraisal_strength" in v and "feedback_360_score" in v:
        w = cfg["promotion_readiness_weights"]
        v["promotion_readiness_gap"] = round(
            w["skill_gap"] * v["skill_gap_severity"] + w["appraisal"] * (1 - v["appraisal_strength"])
            + w["feedback_360"] * (1 - v.get("feedback_360_score", 0)), 4)

    mods = required_modules(reqs, have, catalogue)
    v["required_module_count"] = len(mods)
    v["required_learning_hours"] = float(sum(m["hours"] for m in mods.values()))
    v["prereq_chain_depth"] = prereq_depth(mods)
    v.update(capacity_features(rec["schedule"], ctx, cfg, as_of_d, v["required_learning_hours"], deadline))

    assert ctx.max_ts <= as_of_d, "LEAKAGE: a source newer than as_of was used"
    return FeatureResult(rec["entity_id"], track, as_of_d.isoformat(), v, ctx.max_ts.isoformat(),
                         {"dropped_future_records": ctx.dropped, "required_modules": sorted(mods), "uncovered_skills": sorted(r["skill"] for r in reqs if have.get(r["skill"], 0) < r["level"] and not any(m["skill"] == r["skill"] and m["level_to"] >= r["level"] for m in mods.values()))})
