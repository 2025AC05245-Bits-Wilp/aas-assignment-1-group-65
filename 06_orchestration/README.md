# Task 6 - Versioning, Observability & Pipeline Orchestration

One command runs the whole SkillPath AI pipeline, logs every stage, handles failures, versions every run and
checks for drift.

```
Ingestion -> Parsing -> Skill extraction -> Reconciliation -> Quality gates        (Tasks 2-3, src/)
  -> Silver hand-off        only cases whose Silver record passed the gate go on
  -> Feature store          Task 4 (04_feature_engineering/)
  -> Plan & evaluation      Task 5 (05_customised_plan/)
  -> Schedule listener      applies queued schedule-change events (events/inbox/)
  -> Drift monitor          compares the run with the approved baseline
  -> Lineage + release      manifest.json; a run is served only if it did not fail
```

## Run it (from the repository root)

| Command | What it shows |
|---|---|
| `python 06_orchestration/src/orchestrator.py demo` | Every scenario below in one go, plus `execution_logs/DEMO_SUMMARY.md` |
| `python 06_orchestration/src/orchestrator.py run` | Full end-to-end run |
| `python 06_orchestration/src/orchestrator.py run --fail-at feature_store` | A critical stage fails: downstream stages are skipped, the previous release stays live |
| `python 06_orchestration/src/orchestrator.py run --fail-at ingestion --transient` | A transient error is retried and the run recovers |
| `python 06_orchestration/src/orchestrator.py event 06_orchestration/events/samples/EVT-003_sick_leave.json` | Live schedule change: only the listener and drift monitor re-run, using the active release's plans |
| `python 06_orchestration/src/orchestrator.py baseline --from <run_id>` | Approve a run's metrics as the drift baseline |
| `python 06_orchestration/src/orchestrator.py compare <run_a> <run_b>` | Which inputs, configs, code and outputs differ between two runs |
| `python 06_orchestration/src/orchestrator.py verify <run_id>` | What has changed since a run, and whether its stored outputs are intact |
| `python 06_orchestration/src/orchestrator.py rollback --to <run_id>` | Serve an earlier good release again |
| `python -m pytest 06_orchestration/tests -q` | 15 tests |

## Folder layout

| Path | Contents |
|---|---|
| `src/orchestrator.py` | Stage DAG, retries, stage logs, Silver hand-off, schedule listener, release / rollback, commands |
| `src/lineage.py` | SHA-256 versioning of inputs, configs, code, events and outputs; run comparison |
| `src/drift.py` | Drift metrics and continual-learning triggers |
| `config/orchestration.yaml` | Retry policy, Silver-to-case links, listener inbox, drift thresholds |
| `events/inbox/` | Queued schedule-change events applied on every full run |
| `events/samples/` | Events for the live demo (one valid, one malformed) |
| `monitoring/drift_baseline.json` | Approved drift baseline |
| `execution_logs/` | Committed evidence: one folder per run (stage log, summary, manifest, drift report, hand-off, schedule updates, stage logs) |
| `runs/` | Full per-run workspace with the feature store and plans of that run (git-ignored) |
| `docs/VERSIONING_AND_DRIFT.md` | Design: versioning, observability, failure handling, drift triggers, tool choices |

## What each run records

- `stage_log.jsonl`: one line per stage event (`STARTED`, `SUCCESS`, `WARNING`, `RETRYING`, `FAILED`, `SKIPPED`,
  `REUSED`, `EVENT_APPLIED`, `EVENT_REJECTED`, `ALERT`) with timestamps, attempt number, duration and metrics.
- `manifest.json`: dataset, config, code and events versions, the run fingerprint, the git commit, the Task 4
  registry version, rule and scoring versions, and hashes of every output.
- `drift_report.json`: drift metrics and alerts, each with owner, action and re-run scope.
- `handoff/handoff_report.json`: the cases admitted to or blocked from the feature store, with reasons.
- `schedule_updates/`: one file per event with before / after dates and recalculation time, plus the current timelines.

Tasks 4 and 5 run inside a copy in the run folder, so their committed outputs in `04_feature_engineering/` and
`05_customised_plan/` are never overwritten by an orchestrated run.

## Final verified demonstration

The corrected Silver hand-off builds the actual feature contract, rather than merely filtering fixture IDs. The 18 December team run passed all 83 tests and demonstrated the full workflow, expected injected failure, retry, cumulative event processing and rollback. See [final validation](../documentation/report/FINAL_VALIDATION.md). The pre-integration drift baseline is intentionally retained as historical evidence; approve a new compatible baseline after review if needed.
