import json
import hashlib

from pathlib import Path
from datetime import datetime, timezone

from src.audit_logger import write_audit_log

RECONCILIATION_VERSION = "1.0.0"


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def generate_requirement_id(employee_id, skill, jd_version):
    value = f"{employee_id}|{skill}|{jd_version}"

    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def run_reconciliation(config, run_id):
    staging_path = Path(config["staging_path"]) / run_id

    extraction_path = Path("outputs/skill_extraction") / run_id

    mapping = load_json("config/document_mapping.json")

    employees = load_json(
        staging_path / "employee_profiles" / "employees.json.parsed.json"
    )["content"]

    job_descriptions = load_json(
        staging_path / "role_profiles" / "job_descriptions.json.parsed.json"
    )["content"]

    employee_lookup = {employee["employee_id"]: employee for employee in employees}

    jd_lookup = {(jd["jd_id"], jd["version"]): jd for jd in job_descriptions}

    additional_requirements = {}
    comparison_results = []
    failed = 0

    for document in mapping["documents"]:
        if not document["reconcile"]:
            continue

        try:
            employee_id = document["employee_id"]
            employee = employee_lookup[employee_id]

            jd = jd_lookup[(employee["jd_id"], employee["jd_version"])]

            source_file = document["source_file"]

            skill_file = extraction_path / source_file

            skill_file = skill_file.with_name(skill_file.name + ".skills.json")

            extracted = load_json(skill_file)

            for item in extracted["skills"]:
                skill = item["skill"]

                existing_requirement = skill in jd["required_skills"]

                comparison_results.append(
                    {
                        "employee_id": employee_id,
                        "skill": skill,
                        "source_file": source_file,
                        "status": (
                            "EXISTING_REQUIREMENT"
                            if existing_requirement
                            else "ADDITIONAL_CANDIDATE"
                        ),
                    }
                )

                if existing_requirement:
                    continue

                requirement_id = generate_requirement_id(
                    employee_id, skill, jd["version"]
                )

                if requirement_id not in additional_requirements:
                    additional_requirements[requirement_id] = {
                        "requirement_id": requirement_id,
                        "employee_id": employee_id,
                        "skill": skill,
                        "proposed_required_level": mapping[
                            "proposed_required_levels"
                        ].get(skill),
                        "formal_jd_id": jd["jd_id"],
                        "formal_jd_version": jd["version"],
                        "reconciliation_status": "ADDITIONAL_CANDIDATE",
                        "approval_status": "PENDING_REVIEW",
                        "approved_by": None,
                        "approved_at": None,
                        "sources": [],
                        "run_id": run_id,
                        "reconciliation_version": RECONCILIATION_VERSION,
                    }

                additional_requirements[requirement_id]["sources"].append(
                    {
                        "source_file": source_file,
                        "source_type": document["source_type"],
                        "source_version": document["source_version"],
                        "source_event_at": document["source_event_at"],
                        "source_checksum": extracted["source_checksum"],
                        "dataset_version": extracted["dataset_version"],
                        "parser_version": extracted["parser_version"],
                        "extractor_version": extracted["extractor_version"],
                        "dictionary_version": extracted["dictionary_version"],
                        "evidence": item["evidence"],
                    }
                )

        except Exception as error:
            failed += 1

            write_audit_log(
                config["log_path"],
                "JD_RECONCILIATION",
                "FAILED",
                run_id=run_id,
                source_file=document["source_file"],
                error_type=type(error).__name__,
            )

    output_path = Path("outputs/reconciliation") / run_id

    output_path.mkdir(parents=True, exist_ok=True)

    result = {
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mapping_version": mapping["version"],
        "comparisons": comparison_results,
        "additional_requirements": list(additional_requirements.values()),
    }

    (output_path / "reconciliation_result.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )

    summary = {
        "comparisons": len(comparison_results),
        "additional_requirements": len(additional_requirements),
        "failed": failed,
    }

    write_audit_log(
        config["log_path"],
        "JD_RECONCILIATION",
        "PARTIAL_FAILURE" if failed else "SUCCESS",
        run_id=run_id,
        **summary,
    )

    return summary
