# SkillPath AI - End-to-End Data & Feature Pipeline for L&D

**Architecting AI Systems (AIML ZG509) - Assignment 1 - Group 65**

SkillPath AI is a prototype data and feature pipeline for Learning & Development across three employee journeys:
new-hire onboarding, internal promotion, and work-stack / PoC shifts. It ingests profiles, JDs, feedback, learning
catalogues and schedule signals; validates and privacy-scrubs them; builds a leakage-safe feature store; generates
prerequisite-ordered training plans with evaluation criteria; and recalculates timelines when work schedules change.
Task 6 orchestrates all of it with stage logs, versioning and drift monitoring.

AI recommends and drafts; humans review and approve. The system never approves a promotion or fails a probation by itself.

## Repository layout (by pipeline stage)

| Task | Folder / files | What it contains |
|---|---|---|
| 1. CONOPS & problem framing | `documentation/CONOPS/` | Personas, journeys, run modes, metrics, must-not-do boundaries |
| 2. Ingestion & multi-layer storage | `src/ingestion.py`, `src/document_parser.py`, `src/skill_extractor.py`, `src/reconciliation.py`, `src/storage.py`, `src/warehouse.py`, `src/vector_store.py`, `src/operational_store.py`, `scripts/` | Bronze ingestion with checksums and retries, parsing, skill extraction, JD reconciliation, Silver (Parquet), DuckDB (OLAP), ChromaDB (vector), SQLite (OLTP) |
| 3. Profiling, quality gates & privacy | `src/quality_gates.py`, `src/privacy.py`, `src/access_control.py`, `config/quality_rules.json`, `config/rbac_policy.json` | Schema, range, version and conflict checks; quarantine with routing; PII masking; role-based access |
| 4. Feature store & skew/leakage prevention | `04_feature_engineering/` | Shared offline/online feature logic, registry with definition hashes, point-in-time retrieval, skew/leakage/fairness proofs |
| 5. Plan, evaluation & schedule engine | `05_customised_plan/` | Prerequisite-ordered plans, evaluation rubrics, event-driven timeline recalculation |
| 6. Versioning, observability & orchestration | `06_orchestration/` | End-to-end orchestrator, stage logs, failure handling, schedule listener, lineage manifests, drift triggers, execution logs |
| Shared | `config/`, `data/input/`, `tests/` | Pipeline configuration, synthetic input data (4 cases incl. one malformed), tests for Tasks 2-3 |
| Reports | `documentation/task_0N/` | One Word document per task, in the same format |

Generated folders (`data/bronze`, `data/staging`, `data/silver`, `data/quarantine`, `logs/`, `outputs/`,
`storage/`, `06_orchestration/runs/`) are created at run time and are not committed.

## Setup

Python 3.10 or later.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run

All commands are run from the repository root.

**Everything at once (Task 6):**

```bash
python 06_orchestration/src/orchestrator.py run    # full pipeline, Tasks 2-5 plus listener and drift monitor
python 06_orchestration/src/orchestrator.py demo   # every Task 6 scenario + 06_orchestration/execution_logs/DEMO_SUMMARY.md
```

**Individual tasks:**

| Task | Command | Output |
|---|---|---|
| 2-3 | `python main.py` | Bronze, Staging, Silver and Quarantine under `data/`, audit log in `logs/` |
| 2 | `python -m scripts.demo_storage` | Silver, DuckDB, SQLite and ChromaDB demos |
| 3 | `python -m scripts.demo_quality_gates` | Pass vs quarantine summary, PII masking, RBAC checks |
| 4 | `python 04_feature_engineering/src/run_pipeline.py` | Feature store, feature vectors and proofs in `04_feature_engineering/outputs/` |
| 5 | `python 05_customised_plan/src/run_part5.py` | Plans, timelines and before/after comparison in `05_customised_plan/outputs/` |
| 6 | `python 06_orchestration/src/orchestrator.py event 06_orchestration/events/samples/EVT-003_sick_leave.json` | Live schedule change applied to the active release |

More Task 6 commands (`compare`, `verify`, `rollback`, `baseline`) are described in `06_orchestration/README.md`.

## Tests

```bash
python -m pytest -q
```

83 tests: 44 original Tasks 2–3 tests, 6 integration regressions, 10 Task 4, 8 Task 5 and 15 Task 6. The final team JUnit report records 83 passed, 0 failures/errors/skips in 4.354 seconds.

## Synthetic cases

| Case | Journey | Data | Outcome |
|---|---|---|---|
| NH-001 / E001 | New-hire onboarding | Resume, interview positives and gaps, JD, Week-1 unsaid responsibilities | Plan generated |
| PR-002 / E002 | Internal promotion | Current vs target JD, appraisals, 360 feedback | Plan generated |
| PC-003 / E003 | PoC shift | Current stack, PoC brief, target platform, tight deadline | Plan generated; flagged AT_RISK for a human decision |
| BAD-004 / E004 | Malformed record | Missing JD version, exposed PII, contradictory fields | Quarantined by the quality gate; never reaches the feature store |

## Documentation

| Document | Location |
|---|---|
| Task 1 - CONOPS & Problem Framing | `documentation/CONOPS/AAS_Assignment_1_Group_65_CONOPS.docx` |
| Task 2 - Ingestion & Storage | `documentation/task_02/AAS_Assignment_1_Group_65_Task2_Ingestion_and_Storage.docx` |
| Task 3 - Data Quality | `documentation/task_03/AAS_Assignment_1_Group_65_Task3_Data_Quality.docx` |
| Task 4 - Feature Store | `documentation/task_04/AAS_Assignment_1_Group_65_Task4_Feature_Store.docx` |
| Task 5 - Plan & Schedule Engine | `documentation/task_05/AAS_Assignment_1_Group_65_Task5_Plan_and_Schedule_Engine.docx` |
| Task 6 - Orchestration & Versioning | `documentation/task_06/AAS_Assignment_1_Group_65_Task6_Orchestration_and_Versioning.docx` |

All data in this repository is synthetic. Personal data is masked before it reaches the Silver layer.

## Final integrated validation (18 December 2026)

The corrected pipeline builds its feature cases and module/rubric catalogue from validated Silver records using `src/feature_handoff.py` and `config/feature_handoff.json`. Standalone Task 4/5 scripts retain older regression fixtures; they are not the integrated employee plans. All 83 tests passed in the committed team run. See [final validation and assignment coverage](documentation/report/FINAL_VALIDATION.md) and [demo summary](06_orchestration/execution_logs/DEMO_SUMMARY.md) for authoritative current results. The older drift baseline needs review after the feature population change.

On-demand draft: `python -m scripts.employee_plan E001`. Optional validated warehouse/vector publication: `python -m scripts.publish_run_stores --run-id RUN_ID` (use a local successful run). The standalone store demos remain supported. The final PDF must reflect the new evidence; submit a compact archive ≤8 MB or accessible Drive links plus a ≤5-minute demonstration.
