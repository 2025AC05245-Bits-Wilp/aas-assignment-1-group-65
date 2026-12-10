import json

from pathlib import Path

from src.reconciliation import run_reconciliation, generate_requirement_id


def test_requirement_id_is_consistent():
    first = generate_requirement_id("E001", "Internal CI/CD", "1.0")

    second = generate_requirement_id("E001", "Internal CI/CD", "1.0")

    assert first == second


def test_additional_requirement(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    run_id = "test-run"

    config = {
        "staging_path": str(tmp_path / "staging"),
        "log_path": str(tmp_path / "test.jsonl"),
    }

    def save_json(path, data):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    save_json(
        "config/document_mapping.json",
        {
            "version": "1.0",
            "documents": [
                {
                    "source_file": "documents/notes.txt",
                    "employee_id": "E001",
                    "source_type": "week1_notes",
                    "source_version": "1.0",
                    "source_event_at": "2026-12-07T10:00:00+05:30",
                    "reconcile": True,
                }
            ],
            "proposed_required_levels": {"Internal CI/CD": 2},
        },
    )

    save_json(
        "staging/test-run/employee_profiles/" "employees.json.parsed.json",
        {"content": [{"employee_id": "E001", "jd_id": "JD001", "jd_version": "1.0"}]},
    )

    save_json(
        "staging/test-run/role_profiles/" "job_descriptions.json.parsed.json",
        {
            "content": [
                {"jd_id": "JD001", "version": "1.0", "required_skills": {"React": 4}}
            ]
        },
    )

    save_json(
        "outputs/skill_extraction/test-run/" "documents/notes.txt.skills.json",
        {
            "source_checksum": "test-checksum",
            "dataset_version": "1.0",
            "parser_version": "1.0.0",
            "extractor_version": "1.0.0",
            "dictionary_version": "1.0",
            "skills": [
                {"skill": "React", "evidence": []},
                {
                    "skill": "Internal CI/CD",
                    "evidence": [{"excerpt": "CI/CD deployment"}],
                },
            ],
        },
    )

    summary = run_reconciliation(config, run_id)

    assert summary["failed"] == 0
    assert summary["additional_requirements"] == 1

    output = json.loads(
        Path(
            "outputs/reconciliation/test-run/" "reconciliation_result.json"
        ).read_text()
    )

    requirement = output["additional_requirements"][0]

    assert requirement["skill"] == "Internal CI/CD"
    assert requirement["approval_status"] == "PENDING_REVIEW"
    assert requirement["proposed_required_level"] == 2
    assert len(requirement["sources"]) == 1
