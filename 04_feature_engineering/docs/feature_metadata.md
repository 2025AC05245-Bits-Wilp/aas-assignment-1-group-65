# Feature Metadata (auto-generated)

Registry: `lnd_unified_feature_store` | version `52c4b7a17b89`


## View: `fitment_gap`

| Feature | Type | Tracks | Source | Formula | Skew safeguard | Leakage safeguard | Fairness safeguard |
|---|---|---|---|---|---|---|---|
| `requirement_coverage` | float | onboarding, promotion, poc_shift | JD / target competency matrix / PoC brief + resume / competency snapshot / skill profile | sum(w_i * min(have_i/need_i, 1)) / sum(w_i) | shared fn compute_features | only latest snapshot with ts <= as_of | no leave/shift inputs |
| `skill_gap_severity` | float | onboarding, promotion, poc_shift | same as requirement_coverage | sum(w_i * max(need_i-have_i,0)/need_i) / sum(w_i)  (= 1 - requirement_coverage) | shared fn | as_of filter | no leave/shift inputs |
| `skill_gap_count` | int | onboarding, promotion, poc_shift | same as requirement_coverage | count(have_i < need_i) | shared fn | as_of filter | no leave/shift inputs |
| `critical_gap_count` | int | onboarding, promotion, poc_shift | same as requirement_coverage | count(w_i >= 3 and have_i < need_i) | shared fn | as_of filter | no leave/shift inputs |
| `interview_strength` | float | onboarding | interview feedback positives (strength 1-3) | mean(strength)/3 | shared fn | interview.ts <= as_of | restricted-visibility source; only aggregate exposed |
| `interview_improvement_severity` | float | onboarding | interview feedback improvement areas (severity 1-3) | mean(severity)/3 ; 0 if none | shared fn | interview.ts <= as_of | restricted-visibility source; only aggregate exposed |
| `week1_unsaid_delta` | float | onboarding | Week-1 unsaid notes reconciled against JD responsibilities | U / (U + 2*n_jd_resp), U = sum(criticality of items with in_jd=false) | shared fn | notes.ts <= as_of | no leave/shift inputs |
| `appraisal_strength` | float | promotion | past appraisals | recency-weighted mean(rating)/5, weight=0.5^(age_days/365) | shared fn | appraisal.ts <= as_of (future cycles dropped and counted) | rating only; no attendance |
| `appraisal_improvement_severity` | float | promotion | appraisal improvement areas | mean(severity)/3 ; 0 if none | shared fn | appraisal.ts <= as_of | no leave/shift inputs |
| `feedback_360_score` | float | promotion | 360 / mentor feedback | mean(score)/5 | shared fn | feedback.ts <= as_of | restricted-visibility source; aggregate only |
| `delivery_velocity_norm` | float | promotion | project delivery history + HRMS available days | story_points_90d / available_days_90d  (available = working days minus approved leave minus shift-off days) | shared fn | delivery.ts <= as_of | denominator excludes leave & rotational off-days, so absence is not penalised |
| `promotion_readiness_gap` | float | promotion | composite (scoring_config.promotion_readiness_weights) | 0.60*skill_gap_severity + 0.25*(1-appraisal_strength) + 0.15*(1-feedback_360_score) | weights versioned in scoring_config | inherits as_of filters | advisory only - humans decide promotion |
| `stack_delta` | float | poc_shift | current skill profile vs PoC target stack | 1 - |current_stack ∩ target_stack| / |target_stack| | shared fn | brief.ts <= as_of | no leave/shift inputs |
| `ramp_urgency` | float | poc_shift | stack_delta + PoC deadline | stack_delta * min(1, 28 / max(days_to_deadline,1)) | shared fn | deadline known at brief.ts | no leave/shift inputs |

## View: `schedule_capacity`

| Feature | Type | Tracks | Source | Formula | Skew safeguard | Leakage safeguard | Fairness safeguard |
|---|---|---|---|---|---|---|---|
| `weekly_available_learning_hours` | float | onboarding, promotion, poc_shift | HRMS leave + roster/shift + calendar | week-1 of capacity model (see below) | same fn for batch and event-driven recalculation | leave/calendar ts <= as_of | consumed by scheduler ONLY; never an input to fitment or readiness scores |
| `avg_learning_hours_4w` | float | onboarding, promotion, poc_shift | same | mean of weekly learning hours over next 4 weeks; weekly = min(cap, free_h) * crunch_factor, free_h=(contracted-leave_h)*(1-committed/contracted), crunch_factor=1-0.75*high_load_weekday_fraction | shared fn | ts <= as_of | scheduler only |
| `min_learning_hours_4w` | float | onboarding, promotion, poc_shift | same | min over next 4 weekly values | shared fn | ts <= as_of | scheduler only |
| `high_load_days_next_8w` | int | onboarding, promotion, poc_shift | sprint/release/audit/travel/PoC calendar | count of distinct weekdays in next 56d covered by a high-load event | shared fn | event.ts (announcement) <= as_of; later-announced events ignored | scheduler only |
| `days_to_next_high_load` | int | onboarding, promotion, poc_shift | same | days from as_of to start of next high-load window (999 if none) | shared fn | announcement ts <= as_of | scheduler only |
| `required_module_count` | int | onboarding, promotion, poc_shift | learning catalogue + gap skills | |gap-covering modules ∪ unmet prerequisite closure| | catalogue version pinned in lineage | n/a | no leave/shift inputs |
| `required_learning_hours` | float | onboarding, promotion, poc_shift | same | sum(hours of required modules) | catalogue version pinned | n/a | no leave/shift inputs |
| `prereq_chain_depth` | int | onboarding, promotion, poc_shift | module prerequisite DAG | longest path (in modules) within the required-module sub-graph (topological depth) | shared fn | n/a | no leave/shift inputs |
| `deadline_pressure_ratio` | float | poc_shift | required hours vs capacity before PoC deadline | required_learning_hours / sum(weekly learning hours until deadline)  (>1 means infeasible at current capacity) | shared fn | deadline known at brief.ts | scheduler only; flags for human re-scoping, not a penalty |

## View: `labels`

| Feature | Type | Tracks | Source | Formula | Skew safeguard | Leakage safeguard | Fairness safeguard |
|---|---|---|---|---|---|---|---|
| `promotion_outcome` | str | promotion | promotion committee decision | label | - | stored with available_at; excluded from feature retrieval | - |
| `poc_outcome` | str | poc_shift | PoC review outcome | label | - | stored with available_at; excluded from feature retrieval | - |
| `post_training_score` | float | onboarding, promotion, poc_shift | post-training rubric score | label | - | stored with available_at; excluded from feature retrieval | - |
