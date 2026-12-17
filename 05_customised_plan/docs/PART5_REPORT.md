# Part 5 – Customised Plan, Evaluation Criteria & Dynamic Schedule Engine

## 1. Objective and scope

Part 5 extends the Task-4 feature-engineering pipeline. It uses the existing synthetic employee records, feature transformation logic, quality gate, module catalogue and scoring configuration. It produces (a) ordered learning plans for onboarding, promotion and work-stack/PoC shift, (b) a post-training evaluation for every selected module, and (c) versioned schedule recalculation when work capacity changes.

The implementation is a deterministic, explainable prototype using Python, JSON and the existing YAML configuration. It does not use an opaque model to decide employee outcomes. AI/automation recommends learning activities and dates; the designated SME/manager evaluates evidence and signs off.

## 2. Inputs and integration with Part 4

| Input | Existing Part-4 source | Part-5 use |
|---|---|---|
| Employee profile, track and point-in-time data | `04_feature_engineering/data/cases.json` | Identify the employee journey and target skills |
| Learning modules, hours and prerequisite edges | `04_feature_engineering/data/module_catalogue.json` | Select modules and build a dependency graph |
| Gap, readiness, urgency and capacity features | `04_feature_engineering/src/feature_logic.py` / `compute_features()` | Drive plan scope and schedule capacity |
| Quality-gate decision | `04_feature_engineering/src/precheck.py` / `validate()` | Prevent malformed records entering plan generation |
| Capacity policy and high-load factors | `04_feature_engineering/config/scoring_config.yaml` | Consistent schedule capacity assumptions |

The Part-5 runner calls the same `compute_features()` used by Part 4. It uses `FeatureResult.audit.required_modules` (the selected gap-covering modules plus unmet prerequisite closure), rather than reimplementing skill-gap calculations. Only cases that pass the existing quality gate proceed. The intentionally malformed `BAD-004` remains quarantined.

## 3. Plan generation logic

### 3.1 Selection

For each valid employee, Part 4's `required_modules()` selects catalogue modules that cover unmet target skills and recursively includes unmet prerequisites. Part 5 uses this set as the plan's module scope. It does not select modules for skills already at or above the required level unless the catalogue's prerequisite closure requires them.

### 3.2 Ordering

A stable Kahn topological sort orders modules. An edge `A → B` means B depends on A. A module is not placed before a selected prerequisite. A cycle in the catalogue raises an error rather than generating an invalid plan. The prototype serialises modules, which is conservative: independent modules are not parallelised, making the timeline easy to audit and dependency-safe.

### 3.3 Three employee tracks

- **Onboarding – NH-001:** Data Engineer L2 learning needs based on resume/JD gaps and Week-1 context already represented in Part-4 features.
- **Promotion – PR-002:** Senior Engineer L4 competency gaps, using only point-in-time competency/appraisal/feedback information available at the feature `as_of` date. Future appraisal/outcome labels are not used to generate the plan.
- **Work-stack/PoC shift – PC-003:** GCP Vertex AI PoC target-skill gaps and the brief's delivery deadline.

## 4. Post-training evaluation mapping

Every generated module includes:

1. A hands-on task or PoC/demo deliverable specific to the module's skill.
2. A four-part weighted rubric: technical correctness (40%), practical execution/reproducibility (25%), quality/security/best practices (20%), and explanation/evidence (15%).
3. A minimum pass threshold of 80%.
4. A designated reviewer role based on track, with mandatory human sign-off.

Reviewer mapping:

| Track | Reviewer |
|---|---|
| Onboarding | Assigned Data Engineering SME; reporting manager approves sign-off |
| Promotion | Target-role SME panel; reporting manager validates evidence |
| PoC shift | GCP/Vertex AI PoC technical lead; project manager accepts demo |

The rubric is a learning assessment only. It must not automatically approve a promotion, fail probation, or make an employment decision.

## 5. Dynamic schedule recalculation

### 5.1 Event contract

The prototype reads the event from `05_customised_plan/events/schedule_change_event.json` (the contract the Task 6 listener will deliver). It has `event_id`, `type`, `start`, `end`, `weekly_hours`, `received_at`, `source` and `description`. The sample event is:

- Event: `EVT-RELEASE-CRUNCH-001`
- Type: `capacity_override`
- Window: 21-Dec-2026 to 03-Jan-2027 (inclusive)
- Available learning capacity: 1.5 hours/week instead of the normal 6 hours/week

This represents a two-week release crunch. The event is retained in the revised timeline for auditability.

### 5.2 Recalculation

The scheduler rebuilds the timeline from the original plan and all capacity signals. The baseline already respects what is known at the feature `as_of` date: the employee's high-load calendar events (study capacity at the 1.5 hours/week crunch floor) and approved leave (no study), using the same `ts <= as_of` leakage rule as Task 4. The schedule-change event is then added on top; when several signals cover the same day, the most restrictive one wins. Weekly capacity is spread across weekdays, modules are scheduled in prerequisite order, and each module gets an evaluation checkpoint two days after its last study day (moved to the next weekday when needed). A dependent module starts only after its prerequisite's evaluation checkpoint, so learners are assessed on a prerequisite before building on it. An AT_RISK timeline records the shortfall in days and an action for the PoC lead/manager. Rebuilding from the plan avoids accumulating date-shift errors across repeated events. A production implementation should make event processing idempotent using `event_id`, persist the event stream, and handle event cancellation/correction explicitly.

### 5.3 Versioning and diff

The initial schedule is `timeline-1.0`; the recalculated schedule is `timeline-2.0`. `timeline_diff()` compares each module's start, end and evaluation checkpoint, then records completion-date and deadline-status changes. Both versions are retained in `outputs/part5_demo_outputs.json`.

## 6. Demonstration results

All three valid cases are generated before and after the same two-week release-crunch event. Exact per-module dates, evaluation criteria, event metadata and field-level timeline diffs are in `outputs/part5_demo_outputs.json`; the compact comparison is in `outputs/part5_comparison.csv`.

| Employee | Track | Modules | Learning hours | Baseline completion | After crunch | Deadline status |
|---|---|---:|---:|---|---|---|
| NH-001 | Onboarding | 4 | 36 | 08-Feb-2027 | 11-Feb-2027 | On time → On time |
| PR-002 | Promotion | 5 | 40 | 11-Feb-2027 | 12-Feb-2027 | On time → On time |
| PC-003 | PoC shift | 5 | 46 | 16-Feb-2027 | 26-Feb-2027 | At risk → At risk (shortfall 25 → 35 days) |

The baselines already include known load: NH-001's release (28-Dec to 08-Jan) and leave, PR-002's quarter close (21-Dec to 31-Dec) and PC-003's PoC demo week and leave. The crunch therefore moves PR-002 by only one day, because most of its window overlaps the quarter close the plan already allowed for, while NH-001 and PC-003 move by three and ten days. The PoC case is already at risk under the baseline because the required learning volume exceeds the available capacity before the 22-Jan-2027 deadline. The crunch pushes completion further out. The system flags this honestly instead of silently violating the deadline or prerequisite order. A manager/PoC lead must then decide whether to increase protected learning time, reduce scope, add support, or revise the deadline.

`BAD-004` is quarantined with the same Part-4 validation findings (missing JD version, missing schedule feed, contradictory interview feedback and detected PII); no plan or schedule is generated for it.

## 7. Architecture / execution flow

```text
cases.json + module_catalogue.json + scoring_config.yaml
                    |
             Part-4 quality gate
               /          \
           reject          pass
             |               |
       quarantine      compute_features()
                             |
                    required_modules + capacity
                             |
                       build_plan()
                 /           |           \
           topo order   evaluation map   track reviewer
                 \           |           /
                     schedule_plan()
                             |
                 baseline timeline v1
                             |
             schedule-change event listener
                             |
                recalculate timeline v2
                             |
                  timeline_diff(v1,v2)
                             |
          JSON outputs + CSV comparison + audit
```

## 8. Files added

- `src/plan_engine.py` – prerequisite-safe plan generation and evaluation mapping.
- `src/schedule_engine.py` – event-driven scheduling and versioned timeline diff.
- `src/run_part5.py` – executable demonstration using Part-4 assets.
- `outputs/part5_demo_outputs.json` – full generated plans, rubrics, timelines and diffs.
- `outputs/part5_comparison.csv` – before/after comparison for the three employee cases.
- `docs/PART5_REPORT.md` – design, assumptions, results and limitations.

## 9. Run instructions

From the repository root:

```bash
pip install -r requirements.txt
python 05_customised_plan/src/run_part5.py
python -m pytest -q 05_customised_plan/tests
```

The script writes the Part-5 JSON and CSV outputs to `outputs/`. It uses paths relative to the script, so it can be run from a different current working directory. No external service or API key is required.

## 10. Assumptions and limitations

- The sample schedule begins on 15-Dec-2026, the day after the Part-4 feature `as_of` date. The release-crunch event window is synthetic and is used to demonstrate the required event-driven recalculation.
- Public holidays are not modelled; approved leave and known high-load calendar events are.
- Weekly capacity is distributed evenly across five weekdays. Real HRMS/calendar integrations should provide employee-specific available study slots, holidays, shifts and event priorities.
- Modules are scheduled serially even when independent. This avoids prerequisite violations but may be slower than a resource-constrained parallel scheduler.
- The evaluation tasks and reviewer roles are prototype templates. The organisation's SMEs should approve the final task wording, rubric versions and reviewer assignments.
- The current event type demonstrates a temporary capacity override. A production event schema can add deadline changes, leave windows, cancellations, event precedence and conflict resolution.
- The scheduler reports an at-risk deadline; it does not invent extra capacity or autonomously change a PoC commitment.

## 11. Traceability to the assignment

| Assignment requirement | Evidence |
|---|---|
| Ordered, prerequisite-aware plans for onboarding, promotion and work-stack/PoC shift | `outputs/part5_demo_outputs.json` → `plans` and `baseline_timelines` |
| Post-training task/demo, rubric threshold and reviewer for each module | Each plan module's `evaluation` object |
| Event-driven schedule recalculation | `event` and `disrupted_timelines` in JSON output |
| Shift module dates and evaluation checkpoints without breaking prerequisites | `disrupted_timelines`; module prerequisite fields preserved in plan and timeline |
| Versioned timeline diff | `timeline_diffs` (`timeline-1.0` → `timeline-2.0`) |
| Before/after sample outputs for all three cases | JSON output and `part5_comparison.csv` |
