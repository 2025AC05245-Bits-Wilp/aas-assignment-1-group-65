# Task 5 – Customised Plan, Evaluation Criteria & Dynamic Schedule Engine

Builds on Task 4 (`04_feature_engineering/`): it reuses Task 4's `compute_features()`, quality pre-check,
synthetic cases, module catalogue and scoring configuration from that folder, so there is a single copy of the
feature logic.

## Run (from the repository root)
```bash
pip install -r requirements.txt
python 05_customised_plan/src/run_part5.py
python -m pytest -q 05_customised_plan/tests
```

## Layout
| Path | Purpose |
|---|---|
| `src/plan_engine.py` | Prerequisite-ordered plan generation and per-module evaluation criteria |
| `src/schedule_engine.py` | Event-driven schedule recalculation and versioned timeline diff |
| `src/run_part5.py` | Runs all four cases: plans, baseline and disrupted timelines, diffs |
| `tests/test_part5.py` | Ordering, cycle rejection, recalculation and output coverage tests |
| `outputs/part5_demo_outputs.json` | Full plans, evaluations, timelines and diffs |
| `outputs/part5_comparison.csv` | Before/after summary for the three valid cases |
| `docs/PART5_REPORT.md` | Design, assumptions, results and limitations |

## Integrated execution

Task 6 uses the validated Silver-derived case and rubric catalogue. The root-level outputs above remain standalone regression examples. The integrated E001–E003 cases each receive four modules (18, 18, 24 hours); E004 is blocked. Completion includes the final evaluation checkpoint. See [final validation](../documentation/report/FINAL_VALIDATION.md) for actual before/after dates and run links.
