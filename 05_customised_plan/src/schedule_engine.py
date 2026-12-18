"""Part 5 event-driven scheduler. Rebuilds a serial prerequisite-safe timeline and diffs versions."""
from __future__ import annotations
from datetime import date, timedelta
import copy
import math

EVALUATION_LAG_DAYS = 2   # evaluation checkpoint two days after a module's last study day


def _next_weekday(d):
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _day_capacity(weekly_hours):
    # Spread the weekly study budget over five weekdays.
    return weekly_hours / 5.0


def schedule_plan(plan: dict, start_date: str, base_weekly_hours: float,
                  events: list[dict] | None = None, version: str = "timeline-1",
                  completed: list[dict] | None = None, reschedule_from: str | None = None) -> dict:
    """Serial, prerequisite-safe schedule.

    events: capacity_override signals {start, end, weekly_hours}. Known calendar load, approved leave and
    schedule-change events all use this form. When several cover the same day, the most restrictive wins.
    A module whose prerequisites are in the plan starts only after their evaluation checkpoints.
    """
    base_weekly_hours = float(base_weekly_hours)
    if not math.isfinite(base_weekly_hours) or base_weekly_hours < 0:
        raise ValueError("Weekly capacity must be finite and non-negative")
    if plan["modules"] and base_weekly_hours == 0:
        raise ValueError("Cannot schedule learning with zero permanent capacity")
    events = events or []
    for ev in events:
        if ev["type"] == "capacity_override":
            cap = float(ev["weekly_hours"])
            if not math.isfinite(cap) or cap < 0:
                raise ValueError("Invalid event capacity")
            if date.fromisoformat(ev["start"]) > date.fromisoformat(ev["end"]):
                raise ValueError("Event start is after end")
    overrides = [e for e in events if e["type"] == "capacity_override"]
    current = date.fromisoformat(start_date)
    if reschedule_from:
        current = max(current, date.fromisoformat(reschedule_from))
    scheduled, checkpoint = [], {}
    fixed = {m["module_id"]: m for m in (completed or [])}
    if len(fixed) != len(completed or []): raise ValueError("Duplicate completion evidence")
    if set(fixed) - {m["module_id"] for m in plan["modules"]}: raise ValueError("Unknown completed module")

    def capacity_for(day):
        cap = base_weekly_hours
        for ev in overrides:
            if date.fromisoformat(ev["start"]) <= day <= date.fromisoformat(ev["end"]):
                cap = min(cap, float(ev["weekly_hours"]))
        return cap

    for module in plan["modules"]:
        if module["module_id"] in checkpoint:
            raise ValueError("Duplicate module")
        missing = set(module["prerequisites"]) - checkpoint.keys()
        if missing:
            raise ValueError(f"Unscheduled prerequisites: {sorted(missing)}")
        if module["module_id"] in fixed:
            evidence = fixed[module["module_id"]]
            if not evidence.get("signed_off_by") or not evidence.get("completed_at"):
                raise ValueError("Completed module requires explicit reviewer sign-off and completion date")
            done = date.fromisoformat(evidence["completed_at"])
            if not reschedule_from or done > date.fromisoformat(reschedule_from):
                raise ValueError("Completion evidence is after the reschedule cutoff")
            first = date.fromisoformat(evidence["start_date"])
            last = date.fromisoformat(evidence["end_date"])
            if first > last or last > done or any(first <= checkpoint[p] for p in module["prerequisites"]):
                raise ValueError("Completion evidence violates prerequisite or date ordering")
            scheduled.append({"sequence":module["sequence"], "module_id":module["module_id"],
                              "prerequisites":module["prerequisites"], "estimated_hours":module["estimated_hours"],
                              "start_date":first.isoformat(), "end_date":last.isoformat(),
                              "evaluation_checkpoint":done.isoformat(), "completion_status":"COMPLETED",
                              "signed_off_by":evidence["signed_off_by"]})
            checkpoint[module["module_id"]] = done
            current = max(current, done + timedelta(days=1))
            continue
        gates = [checkpoint[p] for p in module["prerequisites"]]
        if gates:
            current = max(current, max(gates) + timedelta(days=1))
        hours_left = float(module["estimated_hours"])
        if not math.isfinite(hours_left) or hours_left <= 0:
            raise ValueError("Module hours must be finite and positive")
        first_day = last_day = None
        horizon = current + timedelta(days=3650)
        while hours_left > 1e-9:
            if current > horizon: raise ValueError("No feasible schedule within ten-year safety horizon")
            current = _next_weekday(current)
            daily = _day_capacity(capacity_for(current))
            if daily > 1e-9:
                first_day = first_day or current
                hours_left -= min(hours_left, daily)
                last_day = current
            current += timedelta(days=1)
        evaluation_date = _next_weekday(last_day + timedelta(days=EVALUATION_LAG_DAYS))
        scheduled.append({
            "sequence": module["sequence"], "module_id": module["module_id"],
            "prerequisites": module["prerequisites"], "estimated_hours": module["estimated_hours"],
            "start_date": first_day.isoformat(), "end_date": last_day.isoformat(),
            "evaluation_checkpoint": evaluation_date.isoformat(),
        })
        checkpoint[module["module_id"]] = evaluation_date
        current = last_day + timedelta(days=1)

    end_date = max((date.fromisoformat(m["evaluation_checkpoint"]) for m in scheduled), default=date.fromisoformat(start_date))
    deadline = plan.get("target_deadline")
    at_risk = bool(deadline) and end_date > date.fromisoformat(deadline)
    out = {
        "timeline_version": version, "plan_version": plan["plan_version"],
        "entity_id": plan["entity_id"], "start_date": start_date,
        "scheduled_modules": scheduled, "completion_date": end_date.isoformat(),
        "target_deadline": deadline,
        "deadline_status": "AT_RISK" if at_risk else "ON_TIME",
        "events_applied": copy.deepcopy(events),
    }
    if at_risk:
        out["deadline_shortfall_days"] = (end_date - date.fromisoformat(deadline)).days
        out["action_required"] = ("Escalate to the PoC lead/manager: increase protected learning time, "
                                  "reduce PoC scope, add support, or revise the deadline. No automatic change is made.")
    return out


def timeline_diff(before: dict, after: dict) -> dict:
    old = {m["module_id"]: m for m in before["scheduled_modules"]}
    new = {m["module_id"]: m for m in after["scheduled_modules"]}
    keys = ("start_date", "end_date", "evaluation_checkpoint")
    changes = []
    for mid in new:
        a, b = old.get(mid, {}), new[mid]
        if any(a.get(k) != b.get(k) for k in keys):
            changes.append({"module_id": mid, "before": {k: a.get(k) for k in keys},
                            "after": {k: b.get(k) for k in keys}})
    return {"from_version": before["timeline_version"], "to_version": after["timeline_version"],
            "changed_module_count": len(changes), "changes": changes,
            "completion_date_before": before["completion_date"], "completion_date_after": after["completion_date"],
            "deadline_status_before": before["deadline_status"], "deadline_status_after": after["deadline_status"]}
