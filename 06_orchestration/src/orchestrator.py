"""Task 6 - end-to-end orchestrator for the Group 65 SkillPath AI pipeline.

    Ingestion -> Parsing -> Skill extraction -> Reconciliation -> Quality gates   (Tasks 2-3)
      -> Silver hand-off (only cases whose Silver source passed are admitted)
      -> Feature store (Task 4) -> Plan & evaluation generation (Task 5)
      -> Schedule event listener -> Drift monitor -> Lineage manifest + release

Commands (run from the repository root):
    python 06_orchestration/src/orchestrator.py demo                     every scenario below, with a summary
    python 06_orchestration/src/orchestrator.py run                      full pipeline
    python 06_orchestration/src/orchestrator.py run --fail-at feature_store            failure demo
    python 06_orchestration/src/orchestrator.py run --fail-at ingestion --transient    retry demo
    python 06_orchestration/src/orchestrator.py event <event.json>       live schedule change (re-plans only)
    python 06_orchestration/src/orchestrator.py baseline --from <run_id>  approve a run as the drift baseline
    python 06_orchestration/src/orchestrator.py compare <run_a> <run_b>   lineage diff / reproducibility
    python 06_orchestration/src/orchestrator.py verify <run_id>           what changed since a run
    python 06_orchestration/src/orchestrator.py rollback --to <run_id>    serve an earlier good release
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import shutil
import subprocess
import math
import re
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
T6 = HERE.parent
REPO = T6.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))
import drift      # noqa: E402
import lineage    # noqa: E402

PASS_STATUSES = {"PASSED", "PASSED_WITH_FALLBACK"}


class StageError(Exception):
    """A stage failed; the run stops at this stage and every stage that needs it is skipped."""


class TransientStageError(StageError):
    """A failure worth retrying (I/O hiccup, locked file, flaky dependency)."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_cfg():
    return yaml.safe_load((T6 / "config/orchestration.yaml").read_text(encoding="utf-8"))


# --------------------------------------------------------------------------------------------- run context
class Run:
    def __init__(self, cfg, mode, run_root=None, evidence_root=None, parent=None, fail_at=None, transient=False):
        self.cfg, self.mode, self.parent = cfg, mode, parent
        self.run_id = datetime.now().strftime("R%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.run_root = Path(run_root or REPO / cfg["paths"]["run_root"])
        self.evidence_root = Path(evidence_root or REPO / cfg["paths"]["evidence_root"])
        self.dir = self.run_root / self.run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.fail_at, self.transient = fail_at, transient
        self.results, self.data = {}, {}
        self.started_at = now()
        self.pipeline_cfg = json.loads((REPO / "config/pipeline_config.json").read_text(encoding="utf-8"))

    def log(self, stage, status, **detail):
        rec = {"ts": now(), "run_id": self.run_id, "stage": stage, "status": status, **detail}
        line = json.dumps(rec, default=str)
        for path in (self.dir / "stage_log.jsonl", self.run_root / "orchestration_history.jsonl"):
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        shown = " ".join(f"{k}={v}" for k, v in detail.items() if k not in ("traceback", "metrics"))
        print(f"[{rec['ts']}] {stage:<18} {status:<9} {shown}".rstrip(), flush=True)

    @property
    def silver_dir(self):
        rid = self.data.get("pipeline_run_id", self.run_id)
        return REPO / self.pipeline_cfg["silver_path"] / rid

    @property
    def workspace(self):
        return self.dir / "workspace"


def run_stage(run, name, func, attempts, backoff):
    """Run one stage with retries for transient errors and structured start / end / failure logs."""
    for attempt in range(1, attempts + 1):
        run.log(name, "STARTED", attempt=attempt)
        t0 = time.perf_counter()
        try:
            if run.fail_at == name and (not run.transient or attempt == 1):
                exc = TransientStageError if run.transient else StageError
                raise exc(f"injected failure at '{name}' (--fail-at)")
            metrics = func(run) or {}
            status = metrics.pop("_status", "SUCCESS")
            run.log(name, status, attempt=attempt, duration_ms=round((time.perf_counter() - t0) * 1000), metrics=metrics)
            run.results[name] = {"status": status, "attempts": attempt, "metrics": metrics}
            return True
        except Exception as e:  # noqa: BLE001 - every failure is logged and classified
            retry = isinstance(e, (TransientStageError, OSError)) and attempt < attempts
            run.log(name, "RETRYING" if retry else "FAILED", attempt=attempt,
                    duration_ms=round((time.perf_counter() - t0) * 1000),
                    error_type=type(e).__name__, error=str(e).replace(str(REPO), "<repo>"),
                    traceback=traceback.format_exc(limit=3).replace(str(REPO), "<repo>"))
            if retry:
                time.sleep(backoff)
                continue
            run.results[name] = {"status": "FAILED", "attempts": attempt,
                                 "error": f"{type(e).__name__}: {e}".replace(str(REPO), "<repo>")}
            return False
    return False


def execute(run, stages):
    """stages: list of (name, func, needs, critical). A stage runs only if everything it needs succeeded."""
    retry = run.cfg["retry"]
    for name, func, needs, critical in stages:
        blocked = [n for n in needs if run.results.get(n, {}).get("status") not in ("SUCCESS", "WARNING", "REUSED")]
        if blocked:
            run.log(name, "SKIPPED", reason=f"upstream not successful: {', '.join(blocked)}")
            run.results[name] = {"status": "SKIPPED", "blocked_by": blocked}
            continue
        run_stage(run, name, func, retry["max_attempts"], retry["backoff_seconds"])
    return run


# --------------------------------------------------------------------------------------------- Tasks 2-3
def _task2(fn_name, module):
    def stage(run):
        mod = __import__(f"src.{module}", fromlist=[fn_name])
        cwd = os.getcwd()
        os.chdir(REPO)                       # Task-2/3 config paths are relative to the repository root
        (run.dir / "logs").mkdir(exist_ok=True)
        try:
            # Task-2/3 print one JSON audit line per record; keep them in the run log instead of the console.
            with (run.dir / "logs/task2_3_audit.log").open("a", encoding="utf-8") as f, contextlib.redirect_stdout(f):
                summary = getattr(mod, fn_name)(run.pipeline_cfg, run.data["pipeline_run_id"])
        finally:
            os.chdir(cwd)
        if fn_name == "run_quality_gates":
            run.data["quality"] = summary
        summary = dict(summary)
        if summary.get("failed", 0) > 0:
            raise StageError(f"{fn_name} reported {summary['failed']} failed records/files")
        return summary
    return stage


def stage_ingestion(run):
    run.data["pipeline_run_id"] = run.run_id     # Bronze / Staging / Silver folders use the orchestrator run id
    return _task2("run_ingestion", "ingestion")(run)


# --------------------------------------------------------------------------------------------- hand-off
def admit_cases(links, employees, quarantined_keys):
    """Admit a Task-4 case only if its linked Silver employee passed the gate and the journey matches."""
    admitted, blocked = [], []
    by_id = {str(r["employee_id"]): r for r in employees}
    for link in links:
        emp = by_id.get(link["employee_id"])
        if emp is None:
            reason = ("source employee quarantined in Silver gate" if link["employee_id"] in quarantined_keys
                      else "source employee not found in Silver")
            blocked.append({**link, "reason": reason})
        elif emp.get("quality_status") not in PASS_STATUSES:
            blocked.append({**link, "reason": f"Silver status {emp.get('quality_status')}"})
        elif emp.get("journey") != link["journey"]:
            blocked.append({**link, "reason": f"journey mismatch: Silver={emp.get('journey')} case={link['journey']}"})
        else:
            admitted.append({**link, "silver_quality_status": emp["quality_status"],
                             "silver_rules_version": emp.get("quality_rules_version")})
    return admitted, blocked


def stage_silver_handoff(run):
    import pandas as pd
    emp_file = run.silver_dir / "employees.parquet"
    if not emp_file.exists():
        raise StageError(f"Silver employees table missing: {emp_file}")
    employees = pd.read_parquet(emp_file).to_dict(orient="records")
    q_file = REPO / run.pipeline_cfg["quarantine_path"] / run.data["pipeline_run_id"] / "employees.jsonl"
    quarantined = {}
    if q_file.exists():
        for line in q_file.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            quarantined[rec["record_key"]] = sorted({r["code"] for r in rec["reasons"] if r["severity"] == "ERROR"})
    admitted, blocked = admit_cases(run.cfg["case_links"], employees, set(quarantined))
    for b in blocked:
        b["quarantine_reasons"] = quarantined.get(b["employee_id"], [])
    if not admitted:
        raise StageError("no case passed the Silver hand-off; nothing to send to the feature store")
    report = {"silver_dir": str(run.silver_dir.relative_to(REPO).as_posix()), "admitted": admitted, "blocked": blocked}
    (run.dir / "handoff").mkdir(exist_ok=True)
    (run.dir / "handoff/handoff_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    run.data["admitted_cases"] = [a["case_id"] for a in admitted]
    return {"admitted": run.data["admitted_cases"], "blocked": [b["case_id"] for b in blocked]}


# --------------------------------------------------------------------------------------------- Tasks 4-5
def _prepare_workspace(run):
    """Copy Task-4 and Task-5 into the run folder so every run's feature store and plans are kept separately."""
    if run.workspace.exists():
        return
    ignore = shutil.ignore_patterns("outputs", "tests", "__pycache__", "*.pyc", "*.sqlite")
    for d in ("04_feature_engineering", "05_customised_plan"):
        shutil.copytree(REPO / d, run.workspace / d, ignore=ignore)
    from src.feature_handoff import write_contract
    links = [link for link in run.cfg["case_links"] if link["case_id"] in run.data["admitted_cases"]]
    write_contract(run.silver_dir, run.workspace, links, REPO)


def _run_script(run, script, log_name):
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run([sys.executable, str(script)], cwd=run.workspace, capture_output=True, text=True,
                          encoding="utf-8", env=env, timeout=600)
    (run.dir / "logs").mkdir(exist_ok=True)
    (run.dir / "logs" / log_name).write_text(proc.stdout + ("\n--- stderr ---\n" + proc.stderr if proc.stderr else ""),
                                            encoding="utf-8")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
        raise StageError(f"{script.name} exited with {proc.returncode}: {' | '.join(tail)}")


def stage_feature_store(run):
    _prepare_workspace(run)
    _run_script(run, run.workspace / "04_feature_engineering/src/run_pipeline.py", "task4_feature_store.log")
    report = json.loads((run.workspace / "04_feature_engineering/outputs/feature_report.json").read_text(encoding="utf-8"))
    if report["failed_proofs"]:
        raise StageError(f"feature-store proofs failed: {report['failed_proofs']}")
    run.data["registry_version"] = report["registry_version"]
    return {"registry_version": report["registry_version"], "entities": sorted(report["features"]),
            "quarantined_in_task4": [q["entity"] for q in report["quarantined"]], "failed_proofs": []}


def stage_plan_generation(run):
    _run_script(run, run.workspace / "05_customised_plan/src/run_part5.py", "task5_plans.log")
    out = json.loads((run.workspace / "05_customised_plan/outputs/part5_demo_outputs.json").read_text(encoding="utf-8"))
    return {"plans": {e: len(p["modules"]) for e, p in out["plans"].items()},
            "baseline_completion": {e: t["completion_date"] for e, t in out["baseline_timelines"].items()},
            "baseline_at_risk": [e for e, t in out["baseline_timelines"].items() if t["deadline_status"] == "AT_RISK"]}


# --------------------------------------------------------------------------------------------- listener
REQUIRED_EVENT_FIELDS = ("event_id", "type", "start", "end", "weekly_hours", "received_at")


def validate_event(ev):
    if not isinstance(ev, dict): return ["event must be an object"]
    errors = [f"missing {k}" for k in REQUIRED_EVENT_FIELDS if k not in ev]
    if errors: return errors
    if not isinstance(ev["event_id"],str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",ev["event_id"]):
        errors.append("invalid event_id")
    if ev["type"] != "capacity_override": errors.append(f"unsupported type {ev['type']}")
    try:
        from datetime import date
        if date.fromisoformat(ev["start"]) > date.fromisoformat(ev["end"]): errors.append("start is after end")
    except (ValueError, TypeError): errors.append("start/end are not ISO dates")
    try:
        if datetime.fromisoformat(ev["received_at"]).tzinfo is None: errors.append("received_at requires a timezone")
    except (ValueError, TypeError): errors.append("invalid received_at")
    hours=ev["weekly_hours"]
    if isinstance(hours,bool) or not isinstance(hours,(int,float)) or not math.isfinite(hours) or hours<0:
        errors.append("weekly_hours must be a non-negative number")
    if "entity_ids" in ev and (not isinstance(ev["entity_ids"],list) or not ev["entity_ids"] or any(not isinstance(x,str) for x in ev["entity_ids"])):
        errors.append("entity_ids must be a nonempty list of strings")
    return errors


def read_inbox(inbox: Path):
    events = {}
    for p in sorted(inbox.glob("*.json")):
        try:
            value=json.loads(p.read_text(encoding="utf-8"))
            events[p.name]=value if isinstance(value,dict) else {}
        except (ValueError,OSError): events[p.name]={}
    return dict(sorted(events.items(), key=lambda kv: str(kv[1].get("received_at", ""))))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stage_schedule_listener(run):
    """Apply every queued schedule-change event, in arrival order, on top of the Task-5 baseline timelines."""
    ws = run.workspace
    t5 = ws / "05_customised_plan/src"
    sys.path[:0] = [str(ws / "04_feature_engineering/src"), str(t5)]
    try:
        sched = _load("t6_schedule_engine", t5 / "schedule_engine.py")
        part5 = _load("t6_run_part5", t5 / "run_part5.py")
    finally:
        del sys.path[:2]
    out = json.loads((ws / "05_customised_plan/outputs/part5_demo_outputs.json").read_text(encoding="utf-8"))
    cases = {c["entity_id"]: c for c in json.loads((ws / "04_feature_engineering/data/cases.json").read_text(encoding="utf-8"))}
    scfg = yaml.safe_load((ws / "04_feature_engineering/config/scoring_config.yaml").read_text(encoding="utf-8"))
    start = run.cfg["schedule_listener"]["plan_start_date"]
    base_hours = float(scfg["capacity"]["weekly_learning_cap_hours"])

    events = run.data["events"]
    current = {e: t for e, t in out["baseline_timelines"].items()}
    applied = {e: [] for e in current}
    updates_dir = run.dir / "schedule_updates"
    updates_dir.mkdir(exist_ok=True)
    processed, rejected, slip_events, slip_days, latencies = [], [], 0, 0, []
    seen = set()
    for fname, ev in events.items():
        errors = validate_event(ev)
        if errors:
            rejected.append({"file": fname, "errors": errors})
            run.log("schedule_listener", "EVENT_REJECTED", file=fname, errors=errors)
            continue
        if ev["event_id"] in seen or (ev.get("entity_ids") and set(ev["entity_ids"]) - current.keys()):
            rejected.append({"file":fname,"errors":["duplicate event ID or unknown target"]})
            continue
        seen.add(ev["event_id"])
        t0 = time.perf_counter()
        targets = list(dict.fromkeys(ev.get("entity_ids") or current))
        diffs, delayed = {}, False
        for ent in targets:
            applied[ent].append(ev)
            known = part5.known_capacity_signals(cases[ent], scfg)
            version = f"timeline-{len(applied[ent]) + 1}.0"
            revised = sched.schedule_plan(out["plans"][ent], start, min(base_hours, cases[ent]["schedule"].get("protected_weekly_hours", base_hours)), known + applied[ent], version)
            diff = sched.timeline_diff(current[ent], revised)
            days = (datetime.fromisoformat(diff["completion_date_after"]) -
                    datetime.fromisoformat(diff["completion_date_before"])).days
            diff["completion_delay_days"] = days
            diffs[ent] = diff
            current[ent] = revised
            if days > 0:
                delayed = True
                slip_days += days
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)
        latencies.append(latency_ms)
        slip_events += int(delayed)
        (updates_dir / f"{ev['event_id']}.json").write_text(
            json.dumps({"event": ev, "targets": targets, "recalculation_ms": latency_ms, "diffs": diffs}, indent=2),
            encoding="utf-8")
        processed.append(ev["event_id"])
        run.log("schedule_listener", "EVENT_APPLIED", event_id=ev["event_id"], targets=targets, recalculation_ms=latency_ms,
                completion={e: f"{d['completion_date_before']} -> {d['completion_date_after']} ({d['deadline_status_after']})"
                            for e, d in diffs.items()})
    (updates_dir / "current_timelines.json").write_text(json.dumps(current, indent=2), encoding="utf-8")
    from src.operational_store import publish_plan_snapshots
    publish_plan_snapshots(run.dir / "operational.db", out["plans"], current, {e:cases[e].get("target_role_name",cases[e]["track"]) for e in current})
    at_risk = sorted(e for e, t in current.items() if t["deadline_status"] == "AT_RISK")
    run.data["listener"] = {"events_processed": len(processed), "events_rejected": len(rejected),
                            "slippage_events": slip_events, "slippage_days": slip_days, "at_risk_cases": len(at_risk)}
    metrics = {"processed": processed, "rejected": rejected, "slippage_events": slip_events,
               "slippage_days": slip_days, "at_risk": at_risk,
               "completion": {e: t["completion_date"] for e, t in current.items()},
               "max_recalculation_ms": max(latencies, default=0)}
    if rejected:
        metrics["_status"] = "WARNING"
    return metrics


# --------------------------------------------------------------------------------------------- drift
def _history(run, n):
    path = run.run_root / "orchestration_history.jsonl"
    rows = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec["stage"] == "drift_monitor" and rec["status"] in ("SUCCESS", "WARNING") and rec["run_id"] != run.run_id:
                rows.append(rec.get("metrics", {}).get("schedule", {}))
    return rows[-n:]


def stage_drift_monitor(run):
    dcfg = run.cfg["drift"]
    metrics = drift.collect_metrics(run.data.get("quality", {}), run.silver_dir,
                                    run.workspace / "04_feature_engineering/outputs/feature_vectors.csv",
                                    run.data.get("listener", {}))
    base_file = REPO / dcfg["baseline_file"]
    baseline = json.loads(base_file.read_text(encoding="utf-8")) if base_file.exists() else None
    alerts = drift.compare(metrics, baseline["metrics"] if baseline else None, dcfg["thresholds"],
                           _history(run, dcfg["history_window_runs"] - 1))
    report = {"run_id": run.run_id, "baseline_run": baseline.get("run_id") if baseline else None,
              "metrics": metrics, "alerts": alerts}
    (run.dir / "drift_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    for a in alerts:
        run.log("drift_monitor", "ALERT", trigger=a["trigger"], drift_type=a["drift_type"], owner=a["owner"])
    result = {"alerts": [a["trigger"] for a in alerts], "baseline_run": report["baseline_run"],
              "schedule": metrics["schedule"]}
    if baseline is None:
        result["note"] = "no approved baseline yet - run the 'baseline' command"
        result["_status"] = "WARNING"
    return result


# --------------------------------------------------------------------------------------------- finish
def overall_status(run, stages):
    critical = {n for n, _, _, c in stages if c}
    states = {n: r["status"] for n, r in run.results.items()}
    if any(states.get(n) in ("FAILED", "SKIPPED") for n in critical):
        return "FAILED"
    if any(s in ("FAILED", "SKIPPED", "WARNING") for s in states.values()):
        return "SUCCESS_WITH_WARNINGS"
    return "SUCCESS"


def finish(run, stages):
    status = overall_status(run, stages)
    meta = {"run_id": run.run_id, "mode": run.mode, "parent_run": run.parent, "status": status,
            "started_at": run.started_at, "finished_at": now(),
            "pipeline_run_id": run.data.get("pipeline_run_id", run.run_id)}
    manifest = None
    (run.dir / "events.json").write_text(json.dumps(run.data.get("events", {}), indent=2), encoding="utf-8")
    try:
        rule_versions = {"feature_registry_version": run.data.get("registry_version"),
                         "orchestration_version": run.cfg["orchestration_version"],
                         "pipeline_version": run.pipeline_cfg["pipeline_version"]}
        for f, key in (("config/quality_rules.json", "quality_rules_version"),):
            rule_versions[key] = json.loads((REPO / f).read_text(encoding="utf-8")).get("version")
        scfg = yaml.safe_load((REPO / "04_feature_engineering/config/scoring_config.yaml").read_text(encoding="utf-8"))
        rule_versions["scoring_config_version"] = scfg.get("scoring_config_version")
        base_file = REPO / run.cfg["drift"]["baseline_file"]
        rule_versions["drift_baseline_version"] = ("base-" + lineage.sha256_file(base_file)[:12]) if base_file.exists() else None
        events = {k: lineage.sha256_bytes(json.dumps(v, sort_keys=True).encode()) for k, v in run.data.get("events", {}).items()}
        manifest = lineage.build_manifest(REPO, run.dir, meta, events,
                                          run.silver_dir if run.silver_dir.exists() else None, rule_versions)
        if run.parent:
            parent = json.loads((run.run_root / run.parent / "manifest.json").read_text(encoding="utf-8"))
            for k in ("inputs","configs","code"): manifest["detail"][k] = parent["detail"][k]
            for k in ("dataset_version","config_version","code_version","feature_registry_version","quality_rules_version","scoring_config_version","pipeline_version","orchestration_version"):
                manifest["versions"][k] = parent["versions"].get(k)
            manifest["git"] = parent["git"]
            manifest["versions"]["fingerprint"] = lineage.combine({k:manifest["versions"][k] for k in ("dataset_version","config_version","code_version","events_version")})
            (run.dir/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
        run.log("lineage", "SUCCESS", fingerprint=manifest["versions"]["fingerprint"],
                dataset=manifest["versions"]["dataset_version"], code=manifest["versions"]["code_version"])
    except Exception as e:  # noqa: BLE001
        run.log("lineage", "FAILED", error=f"{type(e).__name__}: {e}")
        status = meta["status"] = "FAILED"

    if status != "FAILED":
        promote(run.cfg, run.run_root, run.run_id, f"automatic: run {status}")
        run.log("release", "PROMOTED", active_run=run.run_id)
    else:
        active = read_active(run.run_root)
        run.log("release", "KEPT_PREVIOUS", active_run=active.get("run_id") if active else None,
                reason=f"run status {status}; plans of this run are not served")

    summary = {**meta, "stages": run.results,
               "versions": manifest["versions"] if manifest else None,
               "active_release": (read_active(run.run_root) or {}).get("run_id"),
               "quality":run.data.get("quality", {}), "registry_version":run.data.get("registry_version")}
    (run.dir / "run_summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    export_evidence(run)
    print(f"\nRun {run.run_id}: {status}   (details: {run.dir.relative_to(REPO).as_posix() if run.dir.is_relative_to(REPO) else run.dir})")
    return summary


def export_evidence(run):
    """Small, committable copy of the run: logs, summary, manifest, hand-off, drift and schedule updates."""
    dest = run.evidence_root / run.run_id
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("stage_log.jsonl", "run_summary.json", "manifest.json", "drift_report.json", "events.json"):
        if (run.dir / name).exists():
            shutil.copy2(run.dir / name, dest / name)
    for sub in ("handoff", "schedule_updates", "logs"):
        if (run.dir / sub).exists():
            shutil.copytree(run.dir / sub, dest / sub, dirs_exist_ok=True)


def read_active(run_root):
    p = Path(run_root) / "active_release.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def promote(cfg, run_root, run_id, reason):
    p = Path(run_root) / "active_release.json"
    prev = read_active(run_root)
    history = (prev or {}).get("history", [])
    if prev:
        history.append({"run_id": prev["run_id"], "promoted_at": prev["promoted_at"], "reason": prev["reason"]})
    p.write_text(json.dumps({"run_id": run_id, "promoted_at": now(), "reason": reason, "history": history[-20:]},
                            indent=2), encoding="utf-8")


# --------------------------------------------------------------------------------------------- commands
def pipeline_stages():
    return [
        ("ingestion", stage_ingestion, [], True),
        ("parsing", _task2("run_document_parsing", "document_parser"), ["ingestion"], True),
        ("skill_extraction", _task2("run_skill_extraction", "skill_extractor"), ["parsing"], True),
        ("reconciliation", _task2("run_reconciliation", "reconciliation"), ["skill_extraction"], True),
        ("quality_gates", _task2("run_quality_gates", "quality_gates"), ["reconciliation"], True),
        ("silver_handoff", stage_silver_handoff, ["quality_gates"], True),
        ("feature_store", stage_feature_store, ["silver_handoff"], True),
        ("plan_generation", stage_plan_generation, ["feature_store"], True),
        ("schedule_listener", stage_schedule_listener, ["plan_generation"], True),
        ("drift_monitor", stage_drift_monitor, ["schedule_listener"], False),
    ]


def cmd_run(args, cfg):
    run = Run(cfg, "full", args.run_root, args.evidence_root, fail_at=args.fail_at, transient=args.transient)
    run.data["events"] = read_inbox(REPO / cfg["schedule_listener"]["inbox"])
    run.log("pipeline", "STARTED", mode="full", events_in_inbox=list(run.data["events"]))
    stages = pipeline_stages()
    execute(run, stages)
    return finish(run, stages)


def cmd_event(args, cfg):
    """Live schedule change: queue the event, then re-run only the listener and drift on the active release."""
    run_root = Path(args.run_root or REPO / cfg["paths"]["run_root"])
    active = read_active(run_root)
    if not active:
        sys.exit("No active release yet - run the full pipeline first.")
    parent_dir = run_root / active["run_id"]
    parent_manifest = json.loads((parent_dir / "manifest.json").read_text(encoding="utf-8"))
    current_versions = lineage.current_versions(REPO, {})["versions"]
    if any(current_versions[k] != parent_manifest["versions"].get(k) for k in ("dataset_version", "config_version", "code_version")):
        sys.exit("Source code, input or config has changed; run the full pipeline before applying an event.")
    ev_path = Path(args.event_file)
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    errors = validate_event(ev)
    if errors:
        run_log_reject = {"event_file": ev_path.name, "errors": errors}
        print(json.dumps({"status": "EVENT_REJECTED", **run_log_reject}, indent=2))
        sys.exit("Event rejected: no timeline was changed.")
    inbox = REPO / cfg["schedule_listener"]["inbox"]

    run = Run(cfg, "event", args.run_root, args.evidence_root, parent=active["run_id"])
    shutil.copytree(parent_dir / "workspace", run.workspace)        # reuse the parent's features and plans
    parent_summary = json.loads((parent_dir / "run_summary.json").read_text(encoding="utf-8"))
    event_snapshot = parent_dir / "events.json"
    events = json.loads(event_snapshot.read_text(encoding="utf-8")) if event_snapshot.exists() else read_inbox(inbox)
    if any(e.get("event_id") == ev["event_id"] for e in events.values()):
        sys.exit("Event rejected: event_id already applied to this release.")
    events[ev_path.name] = ev
    if args.queue:
        shutil.copy2(ev_path, inbox / ev_path.name)
    run.data.update({"events": dict(sorted(events.items(), key=lambda kv: str(kv[1].get("received_at", "")))),
                     "pipeline_run_id": parent_summary.get("pipeline_run_id", active["run_id"]),
                     "quality": parent_summary.get("quality", parent_summary["stages"].get("quality_gates", {}).get("metrics", {})),
                     "registry_version": parent_summary.get("registry_version") or parent_summary["stages"]["feature_store"].get("metrics", {}).get("registry_version")})
    run.log("pipeline", "STARTED", mode="event", parent_run=active["run_id"], new_event=ev["event_id"])
    reused = ["ingestion", "parsing", "skill_extraction", "reconciliation", "quality_gates", "silver_handoff",
              "feature_store", "plan_generation"]
    for name in reused:
        run.results[name] = {"status": "REUSED", "from_run": active["run_id"]}
        run.log(name, "REUSED", from_run=active["run_id"])
    stages = [s for s in pipeline_stages() if s[0] not in reused]
    execute(run, stages)
    return finish(run, [s for s in pipeline_stages() if s[0] not in reused])


def _manifest(run_root, run_id):
    p = Path(run_root) / run_id / "manifest.json"
    if not p.exists():
        sys.exit(f"No manifest for run {run_id} under {run_root}")
    return json.loads(p.read_text(encoding="utf-8"))


def cmd_baseline(args, cfg):
    run_root = Path(args.run_root or REPO / cfg["paths"]["run_root"])
    report = json.loads((run_root / args.from_run / "drift_report.json").read_text(encoding="utf-8"))
    out = REPO / cfg["drift"]["baseline_file"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"run_id": args.from_run, "approved_at": now(), "metrics": report["metrics"]}, indent=2),
                   encoding="utf-8")
    shown = out.relative_to(REPO).as_posix() if out.is_relative_to(REPO) else out
    print(f"Drift baseline set from run {args.from_run} -> {shown}")


def cmd_compare(args, cfg):
    run_root = args.run_root or REPO / cfg["paths"]["run_root"]
    diff = lineage.diff_manifests(_manifest(run_root, args.run_a), _manifest(run_root, args.run_b))
    print(json.dumps(diff, indent=2))


def cmd_verify(args, cfg):
    run_root = Path(args.run_root or REPO / cfg["paths"]["run_root"])
    m = _manifest(run_root, args.run_id)
    cur = lineage.current_versions(REPO, m["detail"]["events"])
    now_m = {"versions": {**m["versions"], **cur["versions"]}, "detail": cur, "outputs": m["outputs"]}
    diff = lineage.diff_manifests(m, now_m)
    silver = REPO / json.loads((REPO / "config/pipeline_config.json").read_text())["silver_path"] / m.get("pipeline_run_id",args.run_id)
    broken = lineage.verify_artifacts(run_root / args.run_id, m, silver)
    print(json.dumps({"run_id": args.run_id, "git_commit_of_run": m["git"]["commit"],
                      "inputs_configs_code_unchanged": diff["same_fingerprint"],
                      "changed_since_run": diff["changed_files"],
                      "stored_artifacts_intact": [k for k in m["outputs"] if k not in broken],
                      "stored_artifacts_modified": broken}, indent=2))


def cmd_rollback(args, cfg):
    run_root = Path(args.run_root or REPO / cfg["paths"]["run_root"])
    m = _manifest(run_root, args.to)
    if m["status"] == "FAILED":
        sys.exit(f"Run {args.to} failed; only successful runs can be served.")
    silver = REPO / json.loads((REPO / "config/pipeline_config.json").read_text())["silver_path"] / m.get("pipeline_run_id",args.to)
    broken = lineage.verify_artifacts(run_root / args.to, m, silver)
    if broken:
        sys.exit(f"Run {args.to} artefacts no longer match its manifest: {broken}")
    promote(cfg, run_root, args.to, f"manual rollback: {args.reason}")
    print(f"Active release is now {args.to} (git commit {m['git']['commit']}). "
          f"To rebuild it from source: git checkout {m['git']['commit']} && python 06_orchestration/src/orchestrator.py run")


def cmd_demo(args, cfg):
    """Run every Task-6 scenario in sequence and write execution_logs/DEMO_SUMMARY.md as evidence."""
    roots = {"run_root": args.run_root, "evidence_root": args.evidence_root}
    run_ns = lambda **kw: argparse.Namespace(**{"fail_at": None, "transient": False, **roots, **kw})  # noqa: E731
    base_file = REPO / cfg["drift"]["baseline_file"]
    rows, notes = [], []

    def record(label, s, key_result):
        rows.append((label, s["run_id"], s["mode"], s["status"], key_result))

    print("\n=== 1. Full run ===")
    first = cmd_run(run_ns(), cfg)
    if first["status"] == "FAILED": return first
    if not base_file.exists():
        cmd_baseline(argparse.Namespace(from_run=first["run_id"], **roots), cfg)
        notes.append(f"No drift baseline existed, so run {first['run_id']} was approved as the baseline.")
        record("Full run", first, "no drift baseline yet, so drift_monitor warns; this run becomes the baseline")
    else:
        record("Full run", first, "all stages ran")
    print("\n=== 2. Same inputs again (reproducibility) ===")
    second = cmd_run(run_ns(), cfg)
    if second["status"] == "FAILED": return second
    run_root = Path(args.run_root or REPO / cfg["paths"]["run_root"])
    diff = lineage.diff_manifests(_manifest(run_root, first["run_id"]), _manifest(run_root, second["run_id"]))
    record("Re-run, same inputs", second,
           f"fingerprint same: {diff['same_fingerprint']}; changed outputs: {diff['changed_outputs'] or 'none'}")
    lm = second["stages"]["schedule_listener"]["metrics"]
    hand = second["stages"]["silver_handoff"]["metrics"]
    print("\n=== 3. Critical stage fails ===")
    failed = cmd_run(run_ns(fail_at="feature_store"), cfg)
    record("Injected failure at feature_store", failed,
           "plan_generation, schedule_listener, drift_monitor SKIPPED; previous release kept")
    print("\n=== 4. Transient failure is retried ===")
    retried = cmd_run(run_ns(fail_at="ingestion", transient=True), cfg)
    record("Transient failure at ingestion", retried,
           f"ingestion succeeded on attempt {retried['stages']['ingestion']['attempts']}")
    print("\n=== 5. Live schedule change ===")
    sample = T6 / "events/samples/EVT-003_sick_leave.json"
    live = cmd_event(argparse.Namespace(event_file=str(sample), queue=False, **roots), cfg)
    record("Live event EVT-SICK-LEAVE-003", live,
           f"PC-003 completion {lm['completion']['PC-003']} -> "
           f"{live['stages']['schedule_listener']['metrics']['completion']['PC-003']}; upstream stages REUSED")
    print("\n=== 6. Malformed event ===")
    try:
        cmd_event(argparse.Namespace(event_file=str(T6 / "events/samples/EVT-BAD_invalid_dates.json"), queue=False,
                                     **roots), cfg)
    except SystemExit as e:
        notes.append(f"Malformed event EVT-BAD-004 rejected before any timeline changed ({e}).")
    print("\n=== 7. Rollback ===")
    cmd_rollback(argparse.Namespace(to=second["run_id"], reason="demo: withdraw the live-event timelines", **roots), cfg)
    notes.append(f"Rolled the active release back from {live['run_id']} to {second['run_id']}.")

    alerts = json.loads((run_root / second["run_id"] / "drift_report.json").read_text(encoding="utf-8"))["alerts"]
    v = second["versions"]
    md = ["# Task 6 - demo execution summary", "",
          f"Generated {now()} by `python 06_orchestration/src/orchestrator.py demo`. "
          "Each run's full logs are in the folder of the same name next to this file.", "",
          "| Scenario | Run | Mode | Status | Result |", "|---|---|---|---|---|"]
    md += [f"| {a} | `{b}` | {c} | {d} | {e} |" for a, b, c, d, e in rows]
    md += ["", "## Clean run", "",
           f"- Silver hand-off admitted {', '.join(hand['admitted'])}; blocked {', '.join(hand['blocked'])} "
           "(its Silver record was quarantined).",
           f"- Feature registry version `{v['feature_registry_version']}`; dataset `{v['dataset_version']}`; "
           f"config `{v['config_version']}`; code `{v['code_version']}`; fingerprint `{v['fingerprint']}`.",
           f"- Timelines after the queued events: " + ", ".join(f"{e} {d}" for e, d in lm["completion"].items())
           + f"; AT_RISK: {', '.join(lm['at_risk']) or 'none'}.",
           f"- Drift alerts: {', '.join(a['trigger'] for a in alerts) or 'none'}.", "", "## Notes", ""]
    md += [f"- {n}" for n in notes]
    ev_root = Path(args.evidence_root or REPO / cfg["paths"]["evidence_root"])
    (ev_root / "DEMO_SUMMARY.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n" + "\n".join(md))
    return {"status": "SUCCESS"}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run-root", help=argparse.SUPPRESS)
    p.add_argument("--evidence-root", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--fail-at", choices=[s[0] for s in pipeline_stages()])
    r.add_argument("--transient", action="store_true", help="injected failure succeeds on retry")
    e = sub.add_parser("event")
    e.add_argument("event_file")
    e.add_argument("--queue", action="store_true", help="also copy the event into the inbox")
    b = sub.add_parser("baseline")
    b.add_argument("--from", dest="from_run", required=True)
    c = sub.add_parser("compare")
    c.add_argument("run_a")
    c.add_argument("run_b")
    v = sub.add_parser("verify")
    v.add_argument("run_id")
    rb = sub.add_parser("rollback")
    rb.add_argument("--to", required=True)
    rb.add_argument("--reason", default="requested by operator")
    sub.add_parser("demo", help="run every scenario and write execution_logs/DEMO_SUMMARY.md")
    args = p.parse_args(argv)
    for key in ("run_a", "run_b", "run_id", "to", "from_run"):      # tolerate "R.../" from shell completion
        if getattr(args, key, None):
            setattr(args, key, getattr(args, key).rstrip("/\\"))
    cfg = load_cfg()
    result = {"run": cmd_run, "event": cmd_event, "baseline": cmd_baseline, "compare": cmd_compare,
              "verify": cmd_verify, "rollback": cmd_rollback, "demo": cmd_demo}[args.cmd](args, cfg)
    if isinstance(result, dict) and result.get("status") == "FAILED":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
