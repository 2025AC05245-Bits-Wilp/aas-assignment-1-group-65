# Task 3 – Data Profiling, Quality Gates & Privacy Scrubbing

## 1. Where the gate sits

```
Bronze (raw, checksummed) -> Staging (parsed) -> QUALITY GATE -> Silver (validated, PII-scrubbed)
                                                      |
                                                      +--> Quarantine (held, PII-scrubbed, routed to an owner)
```

`src/quality_gates.py` runs after ingestion, parsing, skill extraction and JD reconciliation (`main.py`).
Only records the gate marks `PASSED` or `PASSED_WITH_FALLBACK` reach Silver. `write_silver_table()` refuses anything else.
Downstream stages (feature store, plan generation) read only from Silver, so quarantined data cannot reach plans or metrics.

All rules are configuration, not code:

| File | Purpose |
|---|---|
| `config/quality_rules.json` | Mandatory fields, types, allowed values, ranges, approved version registry, conflict threshold, fallback defaults, PII patterns |
| `config/rbac_policy.json` | Field-level and row-level access per persona |

## 2. Validation checks

| # | Check | Reason code | Severity | Example in synthetic data |
|---|---|---|---|---|
| 1 | Schema: record is an object, fields have the right type | `INVALID_SCHEMA`, `INVALID_TYPE` | Error | – |
| 2 | Mandatory fields present and non-empty | `MISSING_MANDATORY_FIELD` | Error | E004 has no `jd_version` |
| 3 | Allowed values (journey, priority) | `INVALID_VALUE` | Error | – |
| 4 | Ranges: skill level 0–5, rating 1–5, hours ≥ 0, start week ≤ end week | `OUT_OF_RANGE` | Error | E004 Python = 8 |
| 5 | Version is in the approved registry (JD, competency matrix, catalogue, rubric, feedback, schedule) | `OUTDATED_VERSION` | Error | JD001 v0.9 (superseded by v1.0) |
| 6 | Employee points to an approved JD version | `OUTDATED_JD_REFERENCE`, `UNKNOWN_JD_REFERENCE` | Error | – |
| 7 | Duplicate business keys | `DUPLICATE_KEY` | Error | – |
| 8 | Sharp feedback conflict: reviewers differ by ≥ 3 points on the same employee and skill | `FEEDBACK_CONFLICT` | Error | E004 Python rated 1 and 5 |
| 9 | Catalogue integrity: prerequisites exist, rubric exists, rubric weights add to 100, threshold 1–100 | `INVALID_PREREQUISITE`, `UNKNOWN_RUBRIC`, `INVALID_RUBRIC_WEIGHTS` | Error | – |
| 10 | Referential integrity: feedback/schedule records belong to a known, non-quarantined employee | `UNKNOWN_EMPLOYEE`, `UPSTREAM_EMPLOYEE_QUARANTINED` | Error | FB004/FB005 held because E004 is held |
| 11 | Document provenance: every unstructured file has an employee, source type, version and event time in `document_mapping.json` | `UNMAPPED_DOCUMENT` | Error | `checksum_test.txt` |
| 12 | Missing schedule feed | `MISSING_SCHEDULE_FEED` | Warning + fallback | E004 has no availability feed |
| 13 | PII detected (direct identifiers, email, phone, PAN, Aadhaar, known names) | `PII_EXPOSED`, `PII_MASKED` | Warning + masking | E004 `email`; names in Week-1 notes |

Errors quarantine the record. Warnings let it pass with `review_required = true`.

## 3. Quarantine and fallback routing

- Quarantine is per record, not per file, so one bad employee does not block the other three.
- Each quarantined record is written to `data/quarantine/<run_id>/<dataset>.jsonl`. It carries all reason codes, a human-readable message, who it is routed to, and `resolution_status = PENDING_CORRECTION`.
- Routing: feedback conflicts go to the reporting manager, version problems to the L&D partner, unmapped documents to the data platform admin. Everything else goes to the dataset owner (HR admin for employee and schedule data).
- Cascade: if an employee is quarantined, their feedback, schedule and document records are held too, so no partial profile reaches the feature store.
- Fallback: if an otherwise valid employee has no availability feed, the gate writes a default capacity row (2 h/week, `is_fallback = true`). The employee is marked `PASSED_WITH_FALLBACK` and `review_required`. Plans can still be drafted, but the manager must confirm capacity before approval.
- Quarantined copies are PII-scrubbed as well, so the quarantine zone is not a back door to personal data.
- Every decision (record key, dataset, status, reason codes) is written to the audit log. No personal data goes into the log.
- A run summary is written to `outputs/quality/<run_id>/quality_report.json`.

Result on the group's synthetic data: 64 records checked, 59 passed, 5 quarantined (E004, FB004, FB005, JD001 v0.9, checksum_test.txt). Cases 1–3 (E001, E002, E003) pass. Case 4 (E004) is quarantined.

## 4. Privacy scrubbing

| Data | Treatment |
|---|---|
| Direct identifiers (`employee_name`, `email`, `phone`, address, DOB, Aadhaar, PAN) | Dropped from Silver |
| Free text in structured records | Regex masking: `[EMAIL_REDACTED]`, `[PHONE_REDACTED]`, `[PAN_REDACTED]`, `[AADHAAR_REDACTED]` |
| Names in unstructured documents (resume, Week-1 notes, transcripts, PoC brief) | Replaced with a stable pseudonym `[NAME:E001]`, so text stays linkable to the employee ID without exposing the name |
| Employee ID | Kept. It is an internal pseudonymous key needed to join data. |
| Calendar detail | Only `weekly_learning_hours` is visible to managers and L&D. Shift and leave detail is HR-only. |

Bronze and staging still hold raw data. They are restricted zones that only the pipeline service account and the data platform admin can access.

## 5. Role-based access control

`src/access_control.py` `filter_for_role()` applies `config/rbac_policy.json` to Silver data. Each dataset grant has a row scope (`self` or `all`) and a field list. Every request, granted or denied, is audit-logged.

| Dataset | Employee | Reporting manager | L&D partner | SME assessor | Promotion committee | HR admin |
|---|---|---|---|---|---|---|
| Employee profile | Own record | All | No PII fields | ID, role, skills | ID, roles, skills | All |
| Interview feedback | – | All | – | – | – | All |
| Appraisals / 360 | – | All | – | – | All | – |
| JD, catalogue, rubrics | Read | Read | Read | Catalogue + rubrics | Competency matrix | – |
| Availability | Own hours only | Hours only | Hours only | – | – | All |
| Leave and shifts (calendar) | – | – | – | – | – | All |
| Unstructured documents (masked) | – | All | – | – | – | – |

- Interview notes: only the hiring/reporting manager and HR.
- Promotion committee inputs (appraisals, 360, project history): only the committee and the reporting manager. Never the employee's peers or L&D.
- Calendar details: only HR sees shift and leave. Everyone else sees available learning hours, which is all the planner needs.

## 6. Alignment with India's DPDP Act, 2023 and HR governance

| DPDP principle | How the pipeline applies it |
|---|---|
| Purpose limitation | Data is used only for learning plan and evaluation generation, as stated in the CONOPS. Silver tables carry only the fields needed for that. |
| Data minimisation | Direct identifiers are dropped. Calendar data is reduced to weekly learning hours. Names are pseudonymised. |
| Notice and consent / legitimate use | Employment-related processing is under the employer's legitimate use. Employees are told which sources feed their plan. Optional sources (e.g. Week-1 notes) are recorded with provenance. |
| Accuracy | Quality gates block incomplete, out-of-range, outdated and conflicting data from influencing decisions. Conflicts go to a human for clarification. |
| Right to correction and erasure | Quarantine records are routed to an owner with `PENDING_CORRECTION`. Corrected data is re-ingested as a new versioned run. Per-run folders allow deletion of an employee's data across zones. |
| Storage limitation | Bronze, staging and quarantine are kept for a defined retention period (e.g. 90 days). Silver is kept only while the plan is active. |
| Security safeguards and accountability | RBAC with need-to-know, audit logs of every gate decision and access request, checksums for integrity, no PII in logs. |
| Human oversight (HR governance) | The gate never approves or rejects people. It only holds data. Promotions and probation outcomes stay with humans, as stated in the CONOPS must-not-do list. |

## 7. How to run

```
python main.py                          # full pipeline including quality gates
python -m scripts.demo_quality_gates    # readable pass vs quarantine, masking and RBAC demo
python -m pytest -q                     # all tests
```
