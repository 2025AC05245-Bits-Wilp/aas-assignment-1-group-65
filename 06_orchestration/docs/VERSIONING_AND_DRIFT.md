# Task 6 - Versioning, Monitoring and Drift-Handling Design

## 1. Orchestration

The orchestrator (`src/orchestrator.py`) runs ten stages as a dependency graph. Each stage declares the stages it
needs and whether it is critical.

| # | Stage | Needs | Critical | Code reused |
|---|---|---|---|---|
| 1 | ingestion | - | yes | `src/ingestion.py` (Task 2) |
| 2 | parsing | ingestion | yes | `src/document_parser.py` |
| 3 | skill_extraction | parsing | yes | `src/skill_extractor.py` |
| 4 | reconciliation | skill_extraction | yes | `src/reconciliation.py` |
| 5 | quality_gates | reconciliation | yes | `src/quality_gates.py` (Task 3) |
| 6 | silver_handoff | quality_gates | yes | new: admits only cases whose Silver record passed |
| 7 | feature_store | silver_handoff | yes | `04_feature_engineering/src/run_pipeline.py` (Task 4) |
| 8 | plan_generation | feature_store | yes | `05_customised_plan/src/run_part5.py` (Task 5) |
| 9 | schedule_listener | plan_generation | no | Task 5 `schedule_engine.py` applied to queued events |
| 10 | drift_monitor | schedule_listener | no | new: `src/drift.py` |

**Silver hand-off.** `config/orchestration.yaml` links each Silver employee to the feature case for the same
journey (E001 to NH-001 for onboarding, E002 to PR-002 for promotion, E003 to PC-003 for the PoC shift, and E004 to
BAD-004 for the malformed onboarding record). A case goes to the feature store only if its Silver record has status
PASSED or PASSED_WITH_FALLBACK and the journey matches. E004 is quarantined by the Task 3 gate, so BAD-004 never
reaches the feature store. The reasons are written to `handoff_report.json`.

**Run modes.**
- *Batch*: `run` executes all ten stages.
- *Event-driven*: `event <file>` re-runs only the listener and the drift monitor on the active release's features
  and plans. Upstream stages are logged as `REUSED`, so a schedule change is applied in milliseconds without
  re-ingesting data.
- *On-demand*: `compare`, `verify` and `rollback` work on stored runs.

## 2. Observability: stage-level logging

Every stage writes structured JSON lines to the run's `stage_log.jsonl` and to the global
`runs/orchestration_history.jsonl`:

```json
{"ts": "...", "run_id": "R20261217-213258-e243", "stage": "feature_store", "status": "SUCCESS",
 "attempt": 1, "duration_ms": 458, "metrics": {"registry_version": "52c4b7a17b89", ...}}
```

- **Statuses:** `STARTED`, `SUCCESS`, `WARNING`, `RETRYING`, `FAILED`, `SKIPPED`, `REUSED`, plus the domain events
  `EVENT_APPLIED`, `EVENT_REJECTED` and `ALERT`.
- **Task output:** Tasks 2 and 3 keep their own per-record audit log, captured in `logs/task2_3_audit.log`. The
  console output of Tasks 4 and 5 is kept in `logs/task4_feature_store.log` and `logs/task5_plans.log`.
- **Recalculation time:** the listener records `recalculation_ms` for every event, which is the
  schedule-update-latency NFR from the CONOPS.
- **No personal data in logs:** only IDs, counts and reason codes are logged. Records are PII-masked by Task 3 before
  they reach Silver.

## 3. Failure handling

| Situation | Behaviour |
|---|---|
| Transient error (`TransientStageError`, `OSError`) | The stage is retried (`retry.max_attempts`, with backoff) and the retry is logged as `RETRYING`. |
| Permanent error | The stage is marked `FAILED` with the error type and a short traceback. It is not retried. |
| Critical stage failed | Every stage that needs it is marked `SKIPPED`, and the run status is `FAILED`. |
| Non-critical stage failed | The run finishes as `SUCCESS_WITH_WARNINGS`. |
| Run `FAILED` | Its plans are not served. `active_release.json` keeps pointing at the last good run. |
| Malformed schedule event | The event is rejected with its validation errors and no timeline changes. Other events are still applied. |
| Feature-store proof fails | The skew, leakage or fairness proofs in the Task 4 report must all pass, otherwise the stage fails. |
| Silver table missing or no case admitted | The hand-off stage fails, so nothing unvalidated reaches the feature store. |

`run --fail-at <stage> [--transient]` injects a failure so both paths can be demonstrated and tested.

## 4. Versioning, reproducibility and rollback

Each run's `manifest.json` pins everything by SHA-256 content hash. Line endings are normalised, so Windows and
macOS give the same hash.

| Versioned item | How |
|---|---|
| Datasets | `dataset_version` = hash of every file in `data/input` plus the Task 4 case snapshot and module catalogue. Each Silver table also gets a content hash (the volatile `run_id` column is excluded). |
| Feature definitions | Task 4 `feature_registry_version` (a hash of the definitions and scoring config, carried on every stored value), plus the file hash in `config_version`. |
| Scoring rules and quality rules | `scoring_config_version` and `quality_rules_version`, plus file hashes in `config_version`. |
| Prompts and templates | No LLM prompts are used. The evaluation templates are code in Task 5 and are covered by `code_version`. |
| Code | `code_version` = hash of every stage's Python source. The git commit is also recorded. |
| Schedule events | `events_version` = hash of the events the listener consumed. |
| Generated plans and timelines | Hashes of `feature_vectors.csv`, `part5_demo_outputs.json` and `current_timelines.json`. Each plan also carries its own `plan_version` and each timeline its `timeline_version`. |
| Drift baseline | `drift_baseline_version`. It is kept out of the fingerprint because it changes alerts, not plans. |

- **Fingerprint and reproducibility.** The dataset, config, code and events versions combine into a `fingerprint`.
  Two runs with the same fingerprint must produce identical output hashes. `compare` checks this, and the demo
  shows `fingerprint same: True; changed outputs: none`. If the fingerprints differ, `compare` lists exactly which
  files changed.
- **Lineage.** The run ID is used as the Bronze, Staging, Silver and Quarantine folder name. The manifest links that
  Silver data to the registry version of the feature store built from it and to the plans generated from that.
  Every Task 4 feature value already stores its definition hash.
- **Rollback.** Each run keeps its own feature store, plans and timelines in `runs/<run_id>/workspace`.
  `rollback --to <run_id>` checks that the run did not fail and that its stored outputs still match the manifest,
  then switches `active_release.json` to it. To rebuild a release from source, run `git checkout <commit>` with the
  recorded commit and run the pipeline again; the inputs are in the repository, so the output hashes match.

## 5. Monitoring and continual-learning triggers

The drift monitor computes these metrics on every run (`drift_report.json`):

- **Quality:** quarantine rate and fallback rate.
- **Approved JD versions** (evolving JDs).
- **Promotion bar:** the required skill levels of every promotion target JD.
- **Uncovered skills:** skills a JD requires that no learning module covers (new tech stacks).
- **Feature means:** the mean of every Task 4 feature.
- **Schedule:** events processed, slippage events, slippage days and AT_RISK cases.

It compares them with the approved baseline (`monitoring/drift_baseline.json`) and the recent run history:

| Trigger | Drift type | Fires when | Re-run / retraining scope | Owner |
|---|---|---|---|---|
| DATA_QUALITY_DRIFT | data | the quarantine or fallback rate moves by more than 5 points | ingestion, quality gates | Data steward |
| JD_EVOLUTION | concept | an approved JD version changes | skill extraction, reconciliation, features, plans | L&D partner and hiring manager |
| PROMOTION_BAR_CHANGE | concept | required levels for a promotion target change | promotion-readiness features, plans; SME panel re-validates rubrics | Target-role SME panel |
| NEW_TECH_STACK | concept | a JD needs a skill that no module covers | catalogue (new module and rubric), features, plans | L&D partner and PoC lead |
| FEATURE_DISTRIBUTION_DRIFT | data | a feature mean moves by more than 20% | feature definitions, skew and leakage proofs, back-test | ML / data engineer |
| RECURRING_SCHEDULE_SLIPPAGE | operational / concept | 2 or more slipping events or 7 or more slip days in a run, or slippage in 2 of the last 3 runs | capacity features, plans, listener; recalibrate the weekly learning cap | Manager and L&D partner |
| DEADLINE_RISK_INCREASE | operational | more AT_RISK cases than the baseline | escalate the at-risk cases | Manager or PoC lead |

**Human in the loop.** Every alert has `requires_human_approval: true`. The pipeline never changes rules, the
catalogue, the feature definitions or a promotion or probation decision by itself. An approved change is a new
config, code or baseline version, and the next run records it in the manifest. A new baseline is approved
explicitly with `baseline --from <run_id>`.

**Concept drift from outcomes (future work).** Once real post-training evaluations exist, the Task 5 rubric pass
rates and the measured skill lift become labels. A falling pass rate for a module, or plans that do not close the
gap, would trigger a review of the module and rubric and re-fitting of the scoring weights. Task 4's
point-in-time label store is already in place for this.

In the demo, both queued events push completion dates out, so RECURRING_SCHEDULE_SLIPPAGE fires on every clean run.
The tests cover the other six triggers with simulated drift (`tests/test_orchestration.py`).

## 6. Tool choices

| Need | Prototype choice | Why | Production equivalent |
|---|---|---|---|
| Orchestration | Plain-Python stage graph | No server needed; reuses every Task 2-5 function as-is; easy to test; runs the same on macOS and Windows | Airflow, Prefect or Dagster: the same stages, `needs` and retry settings become a DAG with tasks |
| Dataset and model versioning | SHA-256 manifests plus git | Content hashes are exact and tool-free; the inputs are small and live in git | DVC or lakeFS for large data; an MLflow registry for feature and scoring versions |
| Stage logs | JSON lines | Structured, append-only and easy to query; matches the Task 2 audit-log format | OpenTelemetry to ELK or Grafana Loki, with dashboards and alerts |
| Event listener | A file inbox processed in arrival order | Deterministic and easy to demo | Kafka, or a queue fed by HRMS and calendar webhooks |
| Drift monitoring | Rule-based checks against an approved baseline | Explainable, and works with three cases where statistical tests cannot | Evidently or WhyLabs for PSI and KS tests once volumes grow |

## 7. Known limitations

- **Feature store input.** The feature store reads Task 4's richer case snapshot. The Silver gate decides which cases
  are admitted, but Silver fields are not yet mapped into features one by one. A Silver-to-feature adapter is the
  next step.
- **Listener.** Events are processed on each run or `event` command rather than by a long-running consumer.
