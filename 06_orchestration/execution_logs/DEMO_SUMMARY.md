# Task 6 - demo execution summary

Generated 2026-12-17T19:35:07+00:00 by `python 06_orchestration/src/orchestrator.py demo`. Each run's full logs are in the folder of the same name next to this file.

| Scenario | Run | Mode | Status | Result |
|---|---|---|---|---|
| Full run | `R20261218-010450-5f14` | full | SUCCESS_WITH_WARNINGS | no drift baseline yet, so drift_monitor warns; this run becomes the baseline |
| Re-run, same inputs | `R20261218-010505-bc64` | full | SUCCESS | fingerprint same: True; changed outputs: none |
| Injected failure at feature_store | `R20261218-010506-3499` | full | FAILED | plan_generation, schedule_listener, drift_monitor SKIPPED; previous release kept |
| Transient failure at ingestion | `R20261218-010506-02ca` | full | SUCCESS | ingestion succeeded on attempt 2 |
| Live event EVT-SICK-LEAVE-003 | `R20261218-010507-1a98` | event | SUCCESS | PC-003 completion 2027-02-26 -> 2027-03-05; upstream stages REUSED |

## Clean run

- Silver hand-off admitted NH-001, PR-002, PC-003; blocked BAD-004 (its Silver record was quarantined).
- Feature registry version `52c4b7a17b89`; dataset `ds-cf7545510ffa`; config `cfg-95450bf7fc19`; code `code-c5812704f89c`; fingerprint `e9387ec90f97`.
- Timelines after the queued events: NH-001 2027-02-16, PR-002 2027-02-19, PC-003 2027-02-26; AT_RISK: PC-003.
- Drift alerts: RECURRING_SCHEDULE_SLIPPAGE.

## Notes

- No drift baseline existed, so run R20261218-010450-5f14 was approved as the baseline.
- Malformed event EVT-BAD-004 rejected before any timeline changed (Event rejected: no timeline was changed.).
- Rolled the active release back from R20261218-010507-1a98 to R20261218-010505-bc64.
