# Final integration validation — Group 65

**Code:** [8b2edd4](../../../../commit/8b2edd4359675cdf517aed2d37dca1dd7a95d51a)  
**Execution evidence:** c03beba1d4c2e64934a1168e6351f727cfc20551  
**Recorded date:** 18 December 2026

This addendum supersedes provisional test counts and standalone-case results in older reports. All employee data and approvals are synthetic; plans are drafts requiring human approval.

## Assignment coverage

| Task | Final implementation/evidence |
|---|---|
| 1 CONOPS | Three journeys, roles, human approval, boundaries, metrics and run modes. E001 frontend onboarding, E002 Technical Lead promotion, E003 document-retrieval PoC; E004 malformed. |
| 2 ingestion and storage | 19 files ingested and parsed; one unsupported extension skipped; six documents, 16 grouped skill mentions, 11 JD comparisons and two review candidates. Bronze, Staging and Silver are run-specific. SQLite draft snapshots are integrated. DuckDB and ChromaDB are tested separately; optional validated publication command is available. |
| 3 quality and governance | 64 decisions: 59 passed, zero fallback, five quarantined; no processing failures. E004 blocked. Masking, policy RBAC and fallback tests are included; no production legal or authentication certification. |
| 4 features | Validated Silver-to-feature adapter, 27 definitions, 48 online values, zero failed skew/leakage/fairness proofs. Registry 55bb49b3b7b3. |
| 5 plans and scheduling | Three plans, four modules each; validated rubric versions, practical tasks, thresholds and reviewers; event-driven timeline changes and deadline escalation. |
| 6 orchestration | Successful full and repeated run, failure isolation, retry recovery, event update, rollback, version hashes and drift alerts. |

## Automated verification

[JUnit XML](../../06_orchestration/execution_logs/final_test_results.xml): **83 tests, zero failures, zero errors, zero skipped; 4.354 seconds.** These are committed team execution results, not an independently rerun suite.

## Integrated employee plans and timeline evidence

The [full run summary](../../06_orchestration/execution_logs/R20261218-205907-3433/run_summary.json), [Silver hand-off](../../06_orchestration/execution_logs/R20261218-205907-3433/handoff/handoff_report.json), [feature log](../../06_orchestration/execution_logs/R20261218-205907-3433/logs/task4_feature_store.log) and [plan log](../../06_orchestration/execution_logs/R20261218-205907-3433/logs/task5_plans.log) are the authoritative integrated evidence.

| Employee / case | Modules | Hours | Baseline | Single disruption | Both queued events |
|---|---|---:|---|---|---|
| E001 / NH-001 | M01–M04 | 18 | 2027-01-14 | 2027-01-25 | 2027-02-01 |
| E002 / PR-002 | M05–M08 | 18 | 2027-01-07 | 2027-01-18 | 2027-01-25 |
| E003 / PC-003 | M09–M12 | 24 | 2027-01-21 | 2027-01-29 | 2027-01-29 |

Completion includes final evaluation. E003 is AT_RISK even at baseline; its deadline is 2027-01-11. E001 and E002 have no hard deadline. E004/BAD-004 produces no plan. Root-level `04_feature_engineering/outputs` and `05_customised_plan/outputs` represent standalone legacy regression fixtures; do not cite those as E001–E003 integrated outputs. Integrated results are generated within the run workspace and summarized in the committed logs.

## Task 6 demonstration

[Demo summary](../../06_orchestration/execution_logs/DEMO_SUMMARY.md)

| Scenario | Run | Result |
|---|---|---|
| Full | R20261218-205907-36aa | SUCCESS |
| Identical input repeat | R20261218-205907-3433 | SUCCESS, same fingerprint, no changed outputs |
| Injected feature-store failure | R20261218-205908-700f | Expected FAILED, dependent stages skipped |
| Transient ingestion failure | R20261218-205908-9dff | SUCCESS on retry |
| Live sick leave | R20261218-205909-a0d6 | SUCCESS, PoC completion moved from Jan 29 to Feb 5 |
| Malformed event | EVT-BAD-004 | Rejected without timeline change |
| Rollback | R20261218-205907-3433 | Prior successful release restored, per demo summary |

Registry `55bb49b3b7b3`; dataset `ds-cf7545510ffa`; config `cfg-7a03f442c69c`; code `code-0e53e56acf4a`; repeat fingerprint `2e542af1d579`. The maximum recorded recalculation time was 0.2 ms in this small synthetic local demonstration; not a production SLA. The run manifest identifies code commit 8b2edd4 with uncommitted changes (the evidence commit changes generated outputs only).

The drift monitor raised RECURRING_SCHEDULE_SLIPPAGE and FEATURE_DISTRIBUTION_DRIFT against the pre-integration baseline R20261218-010450-5f14. A feature population/definition change is expected after the integration correction; review and approve a compatible baseline rather than silently suppressing alerts. Real uncovered learning gaps remain separately flagged by the plan engine; catalogue-coverage alerts alone do not establish an employee skill gap.

## Final submission

- Keep the final PDF and code, configs, tests and evidence in an archive under 8 MB, or use the assignment's accessible Google Drive links option.
- Prepare a maximum five-minute video or live demo; show quality/quarantine, all three plans and rubrics, one schedule event and rollback.
- The optional command `python -m scripts.publish_run_stores --run-id R20261218-205907-3433` and on-demand command `python -m scripts.employee_plan E001` can be demonstrated on the local run workspace; the committed logs do not establish that these specific commands were run.
- Do not include .venv, .git, caches, runtime stores or raw employee data in the final package.
