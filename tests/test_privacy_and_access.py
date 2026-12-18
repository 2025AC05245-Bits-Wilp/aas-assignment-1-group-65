import json

from pathlib import Path

import pytest

from src.privacy import compile_patterns, mask_text, scrub_record
from src.access_control import AccessDenied, filter_for_role, load_policy

ROOT = Path(__file__).resolve().parents[1]
PII_RULES = json.loads((ROOT / "config" / "quality_rules.json").read_text(encoding="utf-8"))["pii"]
POLICY = load_policy(ROOT / "config" / "rbac_policy.json")
PATTERNS = compile_patterns(PII_RULES)


def test_mask_text_covers_common_indian_pii():
    text = "Mail a.b@corp.in, phone +91 9876543210, PAN ABCDE1234F, Aadhaar 2345 6789 0123."

    masked, counts = mask_text(text, PATTERNS)

    for value in ["a.b@corp.in", "9876543210", "ABCDE1234F", "2345 6789 0123"]:
        assert value not in masked

    assert counts == {"EMAIL": 1, "PHONE": 1, "PAN": 1, "AADHAAR": 1}


def test_mask_text_pseudonymises_known_names():
    masked, counts = mask_text("Meeting with Asha Rao and asha rao.", PATTERNS, {"Asha Rao": "E001"})

    assert masked == "Meeting with [NAME:E001] and [NAME:E001]."
    assert counts["NAME"] == 2


def test_mask_text_leaves_ids_and_numbers_alone():
    text = "Employee ID: E001, 6 hours per week, week 2 to 3, rating 4."

    masked, counts = mask_text(text, PATTERNS)

    assert masked == text
    assert counts == {}


def test_scrub_record_drops_identifiers_without_mutating_input():
    record = {"employee_id": "E004", "employee_name": "Test", "email": "x@y.com", "notes": ["call 9876543210"]}

    scrubbed, findings = scrub_record(record, PII_RULES, PATTERNS)

    assert "email" not in scrubbed and "employee_name" not in scrubbed
    assert scrubbed["notes"] == ["call [PHONE_REDACTED]"]
    assert record["email"] == "x@y.com"
    assert {f["field"] for f in findings} == {"employee_name", "email", "notes[0]"}


AVAILABILITY = [
    {"employee_id": "E001", "weekly_learning_hours": 6, "shift": "rotational", "schedule_version": "1.0"},
    {"employee_id": "E002", "weekly_learning_hours": 4, "shift": "general", "schedule_version": "1.0"},
]


def test_employee_sees_only_own_records_and_allowed_fields(tmp_path):
    rows = filter_for_role(AVAILABILITY, "availability", "employee", POLICY, tmp_path / "a.jsonl", requester_id="E001")

    assert rows == [{"employee_id": "E001", "weekly_learning_hours": 6}]


def test_ld_partner_cannot_read_interview_feedback(tmp_path):
    log = tmp_path / "a.jsonl"

    with pytest.raises(AccessDenied):
        filter_for_role([{"employee_id": "E001"}], "interview_feedback", "ld_partner", POLICY, log)

    event = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert event["event"] == "DATA_ACCESS" and event["status"] == "DENIED"


def test_only_hr_admin_sees_calendar_details(tmp_path):
    log = tmp_path / "a.jsonl"

    manager_rows = filter_for_role(AVAILABILITY, "availability", "reporting_manager", POLICY, log)
    hr_rows = filter_for_role(AVAILABILITY, "availability", "hr_admin", POLICY, log)

    assert "shift" not in manager_rows[0]
    assert hr_rows[0]["shift"] == "rotational"

    with pytest.raises(AccessDenied):
        filter_for_role([], "leave_and_shifts", "reporting_manager", POLICY, log)


def test_self_scope_without_requester_is_denied(tmp_path):
    with pytest.raises(AccessDenied):
        filter_for_role(AVAILABILITY, "availability", "employee", POLICY, tmp_path / "a.jsonl")
