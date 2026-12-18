import json

from pathlib import Path

import pandas as pd

from src.quality_gates import run_quality_gates

RULES_PATH = Path(__file__).resolve().parents[1] / "config" / "quality_rules.json"
RUN_ID = "test-run"


def valid_employee(employee_id="E001", **overrides):
    record = {
        "employee_id": employee_id,
        "employee_name": "Asha Rao",
        "journey": "onboarding",
        "current_role": "New Hire",
        "target_role": "Frontend Developer",
        "jd_id": "JD001",
        "jd_version": "1.0",
        "skills": {"JavaScript": 4, "React": 3},
    }
    record.update(overrides)
    return record


def availability(employee_id="E001"):
    return {"employee_id": employee_id, "weekly_learning_hours": 6, "shift": "general", "schedule_version": "1.0"}


def feedback(feedback_id, employee_id, rating, skill="React"):
    return {
        "feedback_id": feedback_id,
        "employee_id": employee_id,
        "skill": skill,
        "rating": rating,
        "feedback": "Sample feedback.",
        "reviewer_role": "Technical Interviewer",
        "source_version": "1.0",
    }


JD = {"jd_id": "JD001", "version": "1.0", "role": "Frontend Developer", "required_skills": {"JavaScript": 4, "React": 4}}


def build(tmp_path, employees, jds=None, avail=None, interview=None, documents=None, mapping=None):
    staging = tmp_path / "staging" / RUN_ID

    def put(relative, content, content_type="structured"):
        path = staging / (relative + ".parsed.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "source_file": relative,
                    "source_checksum": "abc",
                    "parser_version": "1.0.0",
                    "content_type": content_type,
                    "content": content,
                }
            ),
            encoding="utf-8",
        )

    put("employee_profiles/employees.json", employees)
    put("role_profiles/job_descriptions.json", jds if jds is not None else [JD])
    put("schedules/availability.json", avail if avail is not None else [availability(e["employee_id"]) for e in employees])

    if interview is not None:
        put("feedback/interview_feedback.json", interview)

    for relative, text in (documents or {}).items():
        put(relative, text, content_type="unstructured")

    mapping_path = tmp_path / "document_mapping.json"
    mapping_path.write_text(json.dumps({"version": "1.0", "documents": mapping or []}), encoding="utf-8")

    return {
        "staging_path": str(tmp_path / "staging"),
        "silver_path": str(tmp_path / "silver"),
        "quarantine_path": str(tmp_path / "quarantine"),
        "quality_report_path": str(tmp_path / "quality"),
        "quality_rules_path": str(RULES_PATH),
        "document_mapping_path": str(mapping_path),
        "log_path": str(tmp_path / "test.jsonl"),
    }


def quarantined(config, dataset):
    path = Path(config["quarantine_path"]) / RUN_ID / f"{dataset}.jsonl"

    if not path.exists():
        return {}

    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return {row["record_key"]: row for row in rows}


def reason_codes(row):
    return {reason["code"] for reason in row["reasons"] if reason["severity"] == "ERROR"}


def silver(config, dataset):
    return pd.read_parquet(Path(config["silver_path"]) / RUN_ID / f"{dataset}.parquet")


def test_valid_records_pass_to_silver(tmp_path):
    config = build(tmp_path, [valid_employee()])

    result = run_quality_gates(config, RUN_ID)

    assert result["quarantined"] == 0
    assert result["failed"] == 0
    assert silver(config, "employees")["employee_id"].tolist() == ["E001"]


def test_missing_mandatory_field_is_quarantined(tmp_path):
    bad = valid_employee("E004")
    bad.pop("jd_version")
    config = build(tmp_path, [valid_employee(), bad])

    run_quality_gates(config, RUN_ID)

    assert "MISSING_MANDATORY_FIELD" in reason_codes(quarantined(config, "employees")["E004"])
    assert silver(config, "employees")["employee_id"].tolist() == ["E001"]


def test_out_of_range_skill_and_wrong_type_are_quarantined(tmp_path):
    config = build(
        tmp_path,
        [valid_employee("E005", skills={"Python": 8}), valid_employee("E006", journey=123)],
    )

    run_quality_gates(config, RUN_ID)
    rows = quarantined(config, "employees")

    assert "OUT_OF_RANGE" in reason_codes(rows["E005"])
    assert "INVALID_TYPE" in reason_codes(rows["E006"])


def test_outdated_jd_version_is_quarantined(tmp_path):
    old_jd = dict(JD, version="0.9")
    config = build(tmp_path, [valid_employee(), valid_employee("E002", jd_version="0.9")], jds=[JD, old_jd])

    run_quality_gates(config, RUN_ID)

    assert "OUTDATED_VERSION" in reason_codes(quarantined(config, "job_descriptions")["JD001|0.9"])
    assert "OUTDATED_JD_REFERENCE" in reason_codes(quarantined(config, "employees")["E002"])


def test_feedback_conflict_quarantines_employee_and_feedback(tmp_path):
    interview = [feedback("FB1", "E004", 1), feedback("FB2", "E004", 5), feedback("FB3", "E001", 4)]
    config = build(tmp_path, [valid_employee(), valid_employee("E004")], interview=interview)

    run_quality_gates(config, RUN_ID)
    rows = quarantined(config, "interview_feedback")

    assert set(rows) == {"FB1", "FB2"}
    assert "FEEDBACK_CONFLICT" in reason_codes(quarantined(config, "employees")["E004"])
    assert silver(config, "interview_feedback")["feedback_id"].tolist() == ["FB3"]


def test_records_of_quarantined_employee_are_held_back(tmp_path):
    bad = valid_employee("E004", skills={"Python": 9})
    config = build(tmp_path, [valid_employee(), bad])

    run_quality_gates(config, RUN_ID)

    assert "UPSTREAM_EMPLOYEE_QUARANTINED" in reason_codes(quarantined(config, "availability")["E004"])
    assert silver(config, "availability")["employee_id"].tolist() == ["E001"]


def test_missing_schedule_feed_uses_fallback(tmp_path):
    config = build(tmp_path, [valid_employee(), valid_employee("E003")], avail=[availability("E001")])

    result = run_quality_gates(config, RUN_ID)

    employees = silver(config, "employees").set_index("employee_id")
    hours = silver(config, "availability").set_index("employee_id")

    assert result["passed_with_fallback"] == 1
    assert employees.loc["E003", "quality_status"] == "PASSED_WITH_FALLBACK"
    assert bool(employees.loc["E003", "review_required"]) is True
    assert hours.loc["E003", "weekly_learning_hours"] == 2
    assert bool(hours.loc["E003", "is_fallback"]) is True


def test_pii_is_removed_from_silver_and_quarantine(tmp_path):
    bad = valid_employee("E004", email="person@example.com", target_role="Dev, call 9876543210")
    bad.pop("jd_version")
    config = build(tmp_path, [valid_employee(), bad])

    run_quality_gates(config, RUN_ID)

    quarantine_text = (Path(config["quarantine_path"]) / RUN_ID / "employees.jsonl").read_text(encoding="utf-8")

    assert "person@example.com" not in quarantine_text
    assert "9876543210" not in quarantine_text
    assert "Asha Rao" not in quarantine_text
    assert "employee_name" not in silver(config, "employees").columns


def test_documents_are_masked_and_unmapped_documents_quarantined(tmp_path):
    documents = {
        "documents/E001_notes.txt": "Employee Name: Asha Rao. Contact asha@corp.example for details.",
        "documents/unknown.txt": "No provenance for this file.",
    }
    mapping = [
        {
            "source_file": "documents/E001_notes.txt",
            "employee_id": "E001",
            "source_type": "week1_notes",
            "source_version": "1.0",
            "source_event_at": "2026-12-07T10:00:00+05:30",
            "reconcile": True,
        }
    ]
    config = build(tmp_path, [valid_employee()], documents=documents, mapping=mapping)

    run_quality_gates(config, RUN_ID)

    text = silver(config, "documents").iloc[0]["content_masked"]

    assert "[NAME:E001]" in text
    assert "[EMAIL_REDACTED]" in text
    assert "Asha Rao" not in text
    assert "UNMAPPED_DOCUMENT" in reason_codes(quarantined(config, "documents")["documents/unknown.txt"])


def test_every_decision_is_audit_logged(tmp_path):
    config = build(tmp_path, [valid_employee(), valid_employee("E004", skills={"Python": 8})])

    run_quality_gates(config, RUN_ID)

    events = [json.loads(line) for line in Path(config["log_path"]).read_text(encoding="utf-8").splitlines()]
    decisions = {(e["dataset"], e["record_key"]): e["status"] for e in events if e["event"] == "QUALITY_GATE" and "record_key" in e}

    assert decisions[("employees", "E001")] == "PASSED"
    assert decisions[("employees", "E004")] == "QUARANTINED"
    assert all("Asha Rao" not in json.dumps(e) for e in events)
