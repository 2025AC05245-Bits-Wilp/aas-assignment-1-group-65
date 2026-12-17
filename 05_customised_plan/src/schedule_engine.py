"""Part 5 event-driven scheduler. Rebuilds a serial prerequisite-safe timeline and diffs versions."""
from __future__ import annotations
from datetime import date, timedelta
import copy


def _next_weekday(d):
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _day_capacity(weekly_hours):
    # Spread the declared weekly study budget over five weekdays.
    return weekly_hours / 5.0


def schedule_plan(plan: dict, start_date: str, base_weekly_hours: float,
                  events: list[dict] | None = None, version: str = "timeline-1") -> dict:
    events = events or []
    capacity_overrides = []
    for event in events:
        if event["type"] == "capacity_override":
            capacity_overrides.append(event)
    current = date.fromisoformat(start_date)
    remaining = 0.0
    week_start = current - timedelta(days=current.weekday())
    week_capacity = base_weekly_hours
    used_this_week = 0.0
    scheduled = []
    module_end = {}

    def capacity_for(day):
        cap = base_weekly_hours
        for ev in capacity_overrides:
            if date.fromisoformat(ev["start"]) <= day <= date.fromisoformat(ev["end"]):
                cap = float(ev["weekly_hours"])
        return cap

    for module in plan["modules"]:
        # Prerequisites are serialised, so this point is always after their completion.
        prereq_ends = [module_end[p] for p in module["prerequisites"] if p in module_end]
        if prereq_ends:
            current = max(current, max(prereq_ends) + timedelta(days=1))
        current = _next_weekday(current)
        hours_left = float(module["estimated_hours"])
        first_day = None
        last_day = None
        while hours_left > 1e-9:
            current = _next_weekday(current)
            cap = capacity_for(current)
            wk = current - timedelta(days=current.weekday())
            if wk != week_start:
                week_start, used_this_week = wk, 0.0
            daily = _day_capacity(cap)
            if daily <= 0:
                current += timedelta(days=1)
                continue
            # At most one day's available study capacity is assigned at a time.
            available = daily
            if available <= 1e-9:
                current += timedelta(days=1)
                continue
            if first_day is None:
                first_day = current
            consumed = min(hours_left, available)
            hours_left -= consumed
            last_day = current
            current += timedelta(days=1)
        evaluation_date = last_day + timedelta(days=2)
        while evaluation_date.weekday() >= 5:
            evaluation_date += timedelta(days=1)
        item = {
            "sequence": module["sequence"], "module_id": module["module_id"],
            "prerequisites": module["prerequisites"], "estimated_hours": module["estimated_hours"],
            "start_date": first_day.isoformat(), "end_date": last_day.isoformat(),
            "evaluation_checkpoint": evaluation_date.isoformat(),
        }
        scheduled.append(item)
        module_end[module["module_id"]] = last_day
        current = last_day + timedelta(days=1)

    end_date = max((date.fromisoformat(m["end_date"]) for m in scheduled), default=date.fromisoformat(start_date))
    deadline = plan.get("target_deadline")
    return {
        "timeline_version": version, "plan_version": plan["plan_version"],
        "entity_id": plan["entity_id"], "start_date": start_date,
        "scheduled_modules": scheduled, "completion_date": end_date.isoformat(),
        "target_deadline": deadline,
        "deadline_status": ("ON_TIME" if not deadline or end_date <= date.fromisoformat(deadline) else "AT_RISK"),
        "events_applied": copy.deepcopy(events),
    }


def timeline_diff(before: dict, after: dict) -> dict:
    old = {m["module_id"]: m for m in before["scheduled_modules"]}
    new = {m["module_id"]: m for m in after["scheduled_modules"]}
    changes = []
    for mid in new:
        a, b = old.get(mid, {}), new[mid]
        if any(a.get(k) != b.get(k) for k in ("start_date", "end_date", "evaluation_checkpoint")):
            changes.append({"module_id": mid, "before": {k: a.get(k) for k in ("start_date", "end_date", "evaluation_checkpoint")},
                            "after": {k: b.get(k) for k in ("start_date", "end_date", "evaluation_checkpoint")}})
    return {"from_version": before["timeline_version"], "to_version": after["timeline_version"],
            "changed_module_count": len(changes), "changes": changes,
            "completion_date_before": before["completion_date"], "completion_date_after": after["completion_date"],
            "deadline_status_before": before["deadline_status"], "deadline_status_after": after["deadline_status"]}
