import json
import math

from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict

from src.audit_logger import write_audit_log
from src.privacy import PRIVACY_VERSION, compile_patterns, mask_text, scrub_record
from src.storage import write_silver_table

QUALITY_GATE_VERSION = "1.0.0"

PASSED = "PASSED"
PASSED_WITH_FALLBACK = "PASSED_WITH_FALLBACK"
QUARANTINED = "QUARANTINED"

# Who has to act on a quarantined record, by reason code.
# Anything not listed goes to the owner_role of the dataset.
ROUTING = {
    "FEEDBACK_CONFLICT": "reporting_manager",
    "OUTDATED_VERSION": "ld_partner",
    "OUTDATED_JD_REFERENCE": "ld_partner",
    "UNKNOWN_JD_REFERENCE": "ld_partner",
    "UNMAPPED_DOCUMENT": "data_platform_admin",
    "UPSTREAM_EMPLOYEE_QUARANTINED": "hr_admin",
    "UNKNOWN_EMPLOYEE": "hr_admin",
}


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def issue(code, field, message, severity="ERROR"):
    return {"code": code, "field": field, "message": message, "severity": severity}


def record_key(record, spec):
    key = spec["key"]

    if isinstance(key, list):
        return "|".join(str(record.get(part)) for part in key)

    return str(record.get(key))


def is_missing(value):
    if value is None:
        return True

    if isinstance(value, str) and not value.strip():
        return True

    if isinstance(value, dict) and not value:
        return True

    return False


def has_type(value, expected):
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    return isinstance(value, {"str": str, "dict": dict, "list": list}[expected])


def validate_record(record, spec, rules):
    """Run all single-record checks. Returns a list of issues."""
    issues = []

    if not isinstance(record, dict):
        return [issue("INVALID_SCHEMA", None, "Record is not a JSON object")]

    for field in spec.get("mandatory", []):
        if field not in record or is_missing(record[field]):
            issues.append(issue("MISSING_MANDATORY_FIELD", field, f"'{field}' is missing or empty"))

    for field, expected in spec.get("types", {}).items():
        if field in record and not is_missing(record[field]) and not has_type(record[field], expected):
            issues.append(issue("INVALID_TYPE", field, f"'{field}' must be of type {expected}"))

    for field, allowed in spec.get("allowed_values", {}).items():
        if field in record and not is_missing(record[field]) and record[field] not in allowed:
            issues.append(issue("INVALID_VALUE", field, f"'{record[field]}' is not one of {allowed}"))

    low, high = rules["skill_level_range"]

    for field in spec.get("skill_fields", []):
        skills = record.get(field)

        if not isinstance(skills, dict):
            continue

        for skill, level in skills.items():
            if not has_type(level, "number") or not low <= level <= high:
                issues.append(
                    issue("OUT_OF_RANGE", f"{field}.{skill}", f"Skill level {level} is outside {low}-{high}")
                )

    low, high = rules["rating_range"]

    for field in spec.get("rating_fields", []):
        value = record.get(field)

        if has_type(value, "number") and not low <= value <= high:
            issues.append(issue("OUT_OF_RANGE", field, f"Rating {value} is outside {low}-{high}"))

    for field in spec.get("positive_numbers", []):
        value = record.get(field)

        if has_type(value, "number") and value <= 0:
            issues.append(issue("OUT_OF_RANGE", field, f"'{field}' must be greater than 0"))

    for field in spec.get("non_negative_numbers", []):
        value = record.get(field)

        if has_type(value, "number") and value < 0:
            issues.append(issue("OUT_OF_RANGE", field, f"'{field}' cannot be negative"))

    if "week_range" in spec:
        start_field, end_field = spec["week_range"]
        start, end = record.get(start_field), record.get(end_field)

        if has_type(start, "number") and has_type(end, "number") and start > end:
            issues.append(issue("INVALID_VALUE", end_field, f"'{end_field}' is before '{start_field}'"))

    version_field = spec.get("version_field")

    if version_field and not is_missing(record.get(version_field)):
        approved = rules["approved_versions"].get(spec["version_category"], [])

        if str(record[version_field]) not in approved:
            issues.append(
                issue(
                    "OUTDATED_VERSION",
                    version_field,
                    f"Version {record[version_field]} is not in the approved registry {approved}",
                )
            )

    return issues


def check_duplicates(records, spec):
    seen = defaultdict(list)

    for index, record in enumerate(records):
        if isinstance(record, dict):
            seen[record_key(record, spec)].append(index)

    duplicates = {}

    for key, indexes in seen.items():
        if len(indexes) > 1:
            for index in indexes:
                duplicates[index] = issue("DUPLICATE_KEY", spec["key"], f"Key '{key}' appears {len(indexes)} times")

    return duplicates


def check_feedback_conflicts(results, rules):
    """Flag sharp disagreement between reviewers on the same employee and skill."""
    ratings = defaultdict(list)

    for dataset, entries in results.items():
        if rules["datasets"][dataset].get("conflict_group") != "feedback":
            continue

        for entry in entries:
            record = entry["record"]

            if has_type(record.get("rating"), "number") and record.get("employee_id") and record.get("skill"):
                ratings[(record["employee_id"], record["skill"])].append(entry)

    conflicted_employees = {}

    for (employee_id, skill), entries in ratings.items():
        values = [entry["record"]["rating"] for entry in entries]
        spread = max(values) - min(values)

        if spread >= rules["feedback_conflict_threshold"]:
            message = (
                f"Reviewers disagree on {skill}: ratings {sorted(values)} "
                f"(spread {spread} >= {rules['feedback_conflict_threshold']})"
            )

            for entry in entries:
                entry["issues"].append(issue("FEEDBACK_CONFLICT", "rating", message))

            conflicted_employees.setdefault(employee_id, []).append(message)

    return conflicted_employees


def check_references(results, rules):
    """Cross-record checks: JD references, catalogue prerequisites and rubrics."""
    jd_versions = defaultdict(set)
    approved_jds = set()

    for entry in results.get("job_descriptions", []):
        record = entry["record"]
        jd_versions[record.get("jd_id")].add(str(record.get("version")))

        if not any(item["severity"] == "ERROR" for item in entry["issues"]):
            approved_jds.add((record.get("jd_id"), str(record.get("version"))))

    for entry in results.get("employees", []):
        record = entry["record"]
        references = [("jd_id", "jd_version"), ("current_jd_id", "current_jd_version")]

        for id_field, version_field in references:
            jd_id, version = record.get(id_field), record.get(version_field)

            if is_missing(jd_id) or is_missing(version):
                continue

            if (jd_id, str(version)) in approved_jds:
                continue

            if str(version) in jd_versions.get(jd_id, set()):
                entry["issues"].append(
                    issue("OUTDATED_JD_REFERENCE", version_field, f"{jd_id} v{version} is not an approved JD version")
                )
            else:
                entry["issues"].append(
                    issue("UNKNOWN_JD_REFERENCE", id_field, f"{jd_id} v{version} does not exist")
                )

    module_ids = {entry["record"].get("module_id") for entry in results.get("learning_catalogue", [])}
    rubric_ids = {entry["record"].get("rubric_id") for entry in results.get("rubrics", [])}

    for entry in results.get("learning_catalogue", []):
        record = entry["record"]

        for prerequisite in record.get("prerequisites") or []:
            if prerequisite not in module_ids:
                entry["issues"].append(
                    issue("INVALID_PREREQUISITE", "prerequisites", f"Prerequisite {prerequisite} does not exist")
                )

        if "rubrics" in results and record.get("rubric_id") not in rubric_ids:
            entry["issues"].append(
                issue("UNKNOWN_RUBRIC", "rubric_id", f"Rubric {record.get('rubric_id')} does not exist")
            )

    for entry in results.get("rubrics", []):
        record = entry["record"]
        criteria = record.get("criteria")

        if isinstance(criteria, dict) and criteria:
            total = sum(value for value in criteria.values() if has_type(value, "number"))

            if total != 100 or any(not has_type(v,"number") or v <= 0 for v in criteria.values()):
                entry["issues"].append(
                    issue("INVALID_RUBRIC_WEIGHTS", "criteria", f"Criteria weights add up to {total}, expected 100")
                )

        threshold = record.get("pass_threshold")

        if has_type(threshold, "number") and not 0 < threshold <= 100:
            entry["issues"].append(issue("OUT_OF_RANGE", "pass_threshold", "Pass threshold must be 1-100"))

    # Invalid/outdated rubrics cannot be used merely because an ID exists.
    rubrics = {e["record"].get("rubric_id"): e for e in results.get("rubrics", []) if not has_errors(e)}
    modules = {e["record"].get("module_id"): e for e in results.get("learning_catalogue", []) if not has_errors(e)}
    for mid, entry in modules.items():
        rec = entry["record"]
        rubric = rubrics.get(rec.get("rubric_id"))
        if not rubric or rubric["record"].get("module_id") != mid:
            entry["issues"].append(issue("INVALID_RUBRIC_REFERENCE", "rubric_id", "Rubric missing, invalid or linked to another module"))
    def walk(mid, path):
        if mid in path: return True
        entry = modules.get(mid)
        if entry is None: return False
        return any(walk(parent, path | {mid}) for parent in entry["record"].get("prerequisites", []))
    for mid, entry in modules.items():
        if walk(mid, set()):
            entry["issues"].append(issue("PREREQUISITE_CYCLE", "prerequisites", "Cyclic prerequisite graph"))
    changed = True
    while changed:
        changed = False
        for mid, entry in modules.items():
            if not has_errors(entry) and any(p not in modules or has_errors(modules[p]) for p in entry["record"].get("prerequisites", [])):
                entry["issues"].append(issue("INVALID_PREREQUISITE", "prerequisites", "Prerequisite not eligible for Silver"))
                changed = True


def has_errors(entry):
    return any(item["severity"] == "ERROR" for item in entry["issues"])


def to_silver_row(record, run_id, status, warnings, rules_version):
    """Flatten nested values to JSON text so every Silver table has a stable schema."""
    row = {}

    for field, value in record.items():
        row[field] = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value

    row["run_id"] = run_id
    row["quality_status"] = status
    row["review_required"] = status != PASSED or bool(warnings)
    row["quality_warnings"] = json.dumps([item["code"] for item in warnings])
    row["quality_rules_version"] = rules_version
    row["quality_gate_version"] = QUALITY_GATE_VERSION
    row["privacy_version"] = PRIVACY_VERSION

    return row


def write_quarantine(quarantine_dir, dataset, entries, owner_role, run_id):
    quarantine_dir.mkdir(parents=True, exist_ok=True)

    with (quarantine_dir / f"{dataset}.jsonl").open("a", encoding="utf-8") as file:
        for entry in entries:
            codes = [item["code"] for item in entry["issues"] if item["severity"] == "ERROR"]

            file.write(
                json.dumps(
                    {
                        "run_id": run_id,
                        "dataset": dataset,
                        "record_key": entry["key"],
                        "status": QUARANTINED,
                        "reasons": entry["issues"],
                        "routed_to": ROUTING.get(codes[0], owner_role) if codes else owner_role,
                        "resolution_status": "PENDING_CORRECTION",
                        "quarantined_at": datetime.now(timezone.utc).isoformat(),
                        "record": entry["scrubbed"],
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )


def log_decision(config, run_id, dataset, entry):
    write_audit_log(
        config["log_path"],
        "QUALITY_GATE",
        entry["status"],
        run_id=run_id,
        dataset=dataset,
        record_key=entry["key"],
        reason_codes=sorted({item["code"] for item in entry["issues"]}),
    )


def process_documents(config, run_id, staging_path, rules, patterns, employee_status, known_names):
    mapping_path = config.get("document_mapping_path", "config/document_mapping.json")
    mapping = {item["source_file"].replace("\\", "/"): item for item in load_json(mapping_path)["documents"]}

    entries = []

    for parsed_file in sorted(staging_path.rglob("*.parsed.json")):
        parsed = load_json(parsed_file)

        if parsed.get("content_type") != "unstructured":
            continue

        source_file = parsed["source_file"].replace("\\", "/")
        provenance = mapping.get(source_file)
        masked, counts = mask_text(parsed["content"], patterns, known_names)
        issues = []

        if provenance is None:
            issues.append(
                issue("UNMAPPED_DOCUMENT", "source_file", "No provenance mapping (employee, source type, version)")
            )
        elif provenance.get("employee_id") and provenance["employee_id"] not in employee_status:
            issues.append(issue("UNKNOWN_EMPLOYEE", "employee_id", "Document has no known employee"))
        elif provenance.get("employee_id") and employee_status.get(provenance["employee_id"]) == QUARANTINED:
            issues.append(
                issue("UPSTREAM_EMPLOYEE_QUARANTINED", "employee_id", f"Employee {provenance['employee_id']} is quarantined")
            )

        for pii_type, count in counts.items():
            issues.append(issue("PII_MASKED", "content", f"{count} x {pii_type} masked", severity="WARNING"))

        record = {
            "source_file": source_file,
            "employee_id": (provenance or {}).get("employee_id"),
            "source_type": (provenance or {}).get("source_type"),
            "source_version": (provenance or {}).get("source_version"),
            "source_event_at": (provenance or {}).get("source_event_at"),
            "source_checksum": parsed.get("source_checksum"),
            "parser_version": parsed.get("parser_version"),
            "content_masked": masked,
            "pii_masked_counts": counts,
        }

        entries.append(
            {
                "key": source_file,
                "record": record,
                "scrubbed": record,
                "issues": issues,
                "status": QUARANTINED if any(item["severity"] == "ERROR" for item in issues) else PASSED,
            }
        )

    return entries


def run_quality_gates(config, run_id):
    rules = load_json(config.get("quality_rules_path", "config/quality_rules.json"))
    patterns = compile_patterns(rules["pii"])

    staging_path = Path(config["staging_path"]) / run_id
    quarantine_dir = Path(config["quarantine_path"]) / run_id
    report_dir = Path(config.get("quality_report_path", "outputs/quality")) / run_id

    results = {}
    missing_datasets = []
    failed = 0

    # 1. Load every registered dataset and run single-record checks.
    for dataset, spec in rules["datasets"].items():
        parsed_file = staging_path / (spec["file"] + ".parsed.json")

        if not parsed_file.exists():
            missing_datasets.append(dataset)
            write_audit_log(config["log_path"], "QUALITY_GATE", "DATASET_MISSING", run_id=run_id, dataset=dataset)
            continue

        try:
            content = load_json(parsed_file)["content"]
            records = content if isinstance(content, list) else [content]
            duplicates = check_duplicates(records, spec)

            results[dataset] = []

            for index, record in enumerate(records):
                issues = validate_record(record, spec, rules)

                if index in duplicates:
                    issues.append(duplicates[index])

                results[dataset].append(
                    {
                        "key": record_key(record, spec) if isinstance(record, dict) else f"row-{index}",
                        "record": record if isinstance(record, dict) else {"raw": record},
                        "issues": issues,
                    }
                )

        except Exception as error:
            failed += 1
            write_audit_log(
                config["log_path"], "QUALITY_GATE", "FAILED", run_id=run_id, dataset=dataset,
                error_type=type(error).__name__,
            )

    # 2. Cross-record checks.
    check_references(results, rules)
    conflicted_employees = check_feedback_conflicts(results, rules)

    employee_entries = results.get("employees", [])
    employee_ids = {entry["record"].get("employee_id") for entry in employee_entries}

    for entry in employee_entries:
        for message in conflicted_employees.get(entry["record"].get("employee_id"), []):
            entry["issues"].append(issue("FEEDBACK_CONFLICT", "feedback", message))

    # 3. Schedule feed check with fallback routing.
    available = {
        entry["record"].get("employee_id")
        for entry in results.get("availability", [])
        if not has_errors(entry)
    }
    fallback_rows = []

    for entry in employee_entries:
        employee_id = entry["record"].get("employee_id")

        if employee_id not in available:
            entry["issues"].append(
                issue(
                    "MISSING_SCHEDULE_FEED",
                    "availability",
                    f"No valid availability feed; default {rules['default_weekly_learning_hours']} h/week used",
                    severity="WARNING",
                )
            )
            entry["fallback"] = True

    # 4. Decide employee status, then cascade to records that depend on the employee.
    employee_status = {}

    for entry in employee_entries:
        if has_errors(entry):
            entry["status"] = QUARANTINED
        elif entry.get("fallback"):
            entry["status"] = PASSED_WITH_FALLBACK
            fallback_rows.append(
                {
                    "employee_id": entry["record"]["employee_id"],
                    "weekly_learning_hours": rules["default_weekly_learning_hours"],
                    "shift": "unknown",
                    "schedule_version": "fallback",
                    "is_fallback": True,
                }
            )
        else:
            entry["status"] = PASSED

        employee_status[entry["record"].get("employee_id")] = entry["status"]

    for dataset, entries in results.items():
        if dataset == "employees":
            continue

        for entry in entries:
            employee_id = entry["record"].get("employee_id")

            if employee_id and "employees" in results:
                if employee_id not in employee_ids:
                    entry["issues"].append(issue("UNKNOWN_EMPLOYEE", "employee_id", f"{employee_id} is not a known employee"))
                elif employee_status.get(employee_id) == QUARANTINED:
                    entry["issues"].append(
                        issue("UPSTREAM_EMPLOYEE_QUARANTINED", "employee_id", f"Employee {employee_id} is quarantined")
                    )

            entry["status"] = QUARANTINED if has_errors(entry) else PASSED

    # 5. Privacy scrubbing (applied to quarantined records too, so quarantine holds no raw PII).
    for dataset, entries in results.items():
        for entry in entries:
            entry["scrubbed"], findings = scrub_record(entry["record"], rules["pii"], patterns)

            for finding in findings:
                if finding["field"] == "employee_name":
                    continue

                entry["issues"].append(
                    issue(
                        "PII_EXPOSED",
                        finding["field"],
                        f"{finding.get('pii_type', 'direct identifier')} {finding['action'].lower()}",
                        severity="WARNING",
                    )
                )

    known_names = {
        entry["record"]["employee_name"]: entry["record"]["employee_id"]
        for entry in employee_entries
        if entry["record"].get("employee_name") and entry["record"].get("employee_id")
    }
    results["documents"] = process_documents(
        config, run_id, staging_path, rules, patterns, employee_status, known_names
    )

    # 6. Route: PASSED -> Silver, QUARANTINED -> quarantine zone. Log every decision.
    if fallback_rows:
        results.setdefault("availability", [])

    summary = {"records_checked": 0, PASSED: 0, PASSED_WITH_FALLBACK: 0, QUARANTINED: 0}
    report = {"run_id": run_id, "datasets": {}, "missing_datasets": missing_datasets}

    for dataset, entries in results.items():
        owner = rules["datasets"].get(dataset, {}).get("owner_role", "data_platform_admin")
        passed_rows, quarantined = [], []

        for entry in entries:
            summary["records_checked"] += 1
            summary[entry["status"]] += 1
            log_decision(config, run_id, dataset, entry)

            if entry["status"] == QUARANTINED:
                quarantined.append(entry)
            else:
                warnings = [item for item in entry["issues"] if item["severity"] == "WARNING"]
                passed_rows.append(
                    to_silver_row(entry["scrubbed"], run_id, entry["status"], warnings, rules["version"])
                )

        if dataset == "availability" and fallback_rows:
            for row in fallback_rows:
                passed_rows.append(
                    to_silver_row(row, run_id, PASSED_WITH_FALLBACK, [issue("MISSING_SCHEDULE_FEED", None, "", "WARNING")], rules["version"])
                )

        if passed_rows:
            write_silver_table(passed_rows, dataset, config, run_id, validation_status=PASSED)

        if quarantined:
            write_quarantine(quarantine_dir, dataset, quarantined, owner, run_id)

        report["datasets"][dataset] = {
            "passed": len(passed_rows),
            "quarantined": [
                {"record_key": entry["key"], "reasons": sorted({item["code"] for item in entry["issues"] if item["severity"] == "ERROR"})}
                for entry in quarantined
            ],
            "warnings": [
                {"record_key": entry["key"], "warnings": sorted({item["code"] for item in entry["issues"] if item["severity"] == "WARNING"})}
                for entry in entries
                if entry["status"] != QUARANTINED and any(item["severity"] == "WARNING" for item in entry["issues"])
            ],
        }

    report_dir.mkdir(parents=True, exist_ok=True)
    report.update(
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "quality_rules_version": rules["version"],
            "quality_gate_version": QUALITY_GATE_VERSION,
            "summary": summary,
        }
    )
    (report_dir / "quality_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    result = {
        "records_checked": summary["records_checked"],
        "passed": summary[PASSED],
        "passed_with_fallback": summary[PASSED_WITH_FALLBACK],
        "quarantined": summary[QUARANTINED],
        "missing_datasets": len(missing_datasets),
        "failed": failed,
    }

    write_audit_log(
        config["log_path"],
        "QUALITY_GATE_COMPLETED",
        "PARTIAL_FAILURE" if failed else "SUCCESS",
        run_id=run_id,
        **result,
    )

    return result
