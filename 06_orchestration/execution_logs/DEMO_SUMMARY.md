# Task 6 - demo execution summary

Generated 2026-12-18T15:29:09+00:00 by `python 06_orchestration/src/orchestrator.py demo`. Each run's full logs are in the folder of the same name next to this file.

| Scenario | Run | Mode | Status | Result |
|---|---|---|---|---|
| Full run | `R20261218-205907-36aa` | full | SUCCESS | all stages ran |
| Re-run, same inputs | `R20261218-205907-3433` | full | SUCCESS | fingerprint same: True; changed outputs: none |
| Injected failure at feature_store | `R20261218-205908-700f` | full | FAILED | plan_generation, schedule_listener, drift_monitor SKIPPED; previous release kept |
| Transient failure at ingestion | `R20261218-205908-9dff` | full | SUCCESS | ingestion succeeded on attempt 2 |
| Live event EVT-SICK-LEAVE-003 | `R20261218-205909-a0d6` | event | SUCCESS | PC-003 completion 2027-01-29 -> 2027-02-05; upstream stages REUSED |

## Clean run

- Silver hand-off admitted NH-001, PR-002, PC-003; blocked BAD-004 (its Silver record was quarantined).
- Feature registry version `55bb49b3b7b3`; dataset `ds-cf7545510ffa`; config `cfg-7a03f442c69c`; code `code-0e53e56acf4a`; fingerprint `2e542af1d579`.
- Timelines after the queued events: NH-001 2027-02-01, PR-002 2027-01-25, PC-003 2027-01-29; AT_RISK: PC-003.
- Drift alerts: RECURRING_SCHEDULE_SLIPPAGE, FEATURE_DISTRIBUTION_DRIFT.

## Notes

- Malformed event EVT-BAD-004 rejected before any timeline changed (Event rejected: no timeline was changed.).
- Rolled the active release back from R20261218-205909-a0d6 to R20261218-205907-3433.
