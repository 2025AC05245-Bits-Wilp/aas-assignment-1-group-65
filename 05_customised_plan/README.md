# Task 4 – Feature Engineering & Unified Feature Store

Shared feature logic for all three tracks (onboarding, promotion, work-stack/PoC shift), a unified
feature store (registry + offline point-in-time + online store), and executable proofs of
skew, leakage and fairness safeguards.

## Run
```bash
pip install -r requirements.txt
python 04_feature_engineering/data/make_synthetic_data.py   # optional: regenerate synthetic cases
python 04_feature_engineering/src/run_pipeline.py            # end-to-end run + proofs
python -m pytest -q 04_feature_engineering/tests             # 10 tests
```
Outputs land in `outputs/` (`run_log.jsonl`, `feature_report.json`, `feature_vectors.csv`, `feature_store.sqlite`)
and `docs/feature_metadata.md` is regenerated from the registry.

## Layout
| Path | Purpose |
|---|---|
| `config/feature_definitions.yaml` | Feature registry: name, source, formula, consumer, skew/leakage/fairness safeguards |
| `config/scoring_config.yaml` | Versioned weights/policy (hashed into definition versions) |
| `data/` | Synthetic cases: CASE-1 new hire, CASE-2 promotion, CASE-3 PoC shift, CASE-4 malformed; module catalogue |
| `src/feature_logic.py` | The single transformation code path (batch, on-demand and event-driven all call it) |
| `src/feature_store.py` | SQLite registry + offline (point-in-time) + online store + label store |
| `src/precheck.py` | Minimal quality gate (schema, JD version, PII, contradictions, missing feed) → quarantine |
| `src/fairness_checks.py` | Counterfactual invariance and cohort parity checks |
| `src/run_pipeline.py` | Orchestrates the stage run, structured logs, proofs |

## Safeguards (where each is enforced)
- **Skew:** one `compute_features()` used everywhere; registry must match code (`validate_registry_vs_code`);
  every stored value carries a definition hash and online reads are refused on mismatch; online-vs-recomputed diff = 0.
- **Leakage:** every source record has `ts`; anything `ts > as_of` is dropped and counted; `source_max_ts <= as_of` asserted;
  offline reads are point-in-time; outcomes live in a separate label table with `available_at`, can't be written as features,
  and training sets reject labels already knowable at the feature date.
- **Fairness:** leave, shift pattern and calendar load feed *only* the capacity features (scheduler consumer), never
  fitment/readiness; productivity is normalised by available days; counterfactual and cohort-parity tests prove it.

## Tool choices & justification
SQLite + YAML registry: zero-infrastructure, reproducible by evaluators, same concepts as Feast
(entity / view / event timestamp / materialize / online read). Production mapping: offline → warehouse (BigQuery/Snowflake),
online → Redis/DynamoDB, registry → Feast or a metadata catalogue; transformation code unchanged.

## Task 5 – Customised plans, evaluations and dynamic schedules

Part 5 is implemented as an integrated extension of the Task-4 assets:

```bash
python src/run_part5.py
python -m pytest -q tests
```

See `docs/PART5_REPORT.md` for the design, assumptions, assignment traceability and sample results. The full generated plans, per-module evaluation criteria, baseline/revised timelines and versioned diffs are in `outputs/part5_demo_outputs.json`; `outputs/part5_comparison.csv` contains the three-case summary.
