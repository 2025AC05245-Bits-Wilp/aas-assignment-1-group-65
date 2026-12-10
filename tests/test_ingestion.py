import json
import shutil

from pathlib import Path
from unittest.mock import patch

import pytest

from src.ingestion import calculate_checksum, ingest_file, run_ingestion


@pytest.fixture
def config(tmp_path):
    input_path = tmp_path / "input"
    input_path.mkdir()

    return {
        "pipeline_name": "SkillPath AI",
        "pipeline_version": "1.0.0",
        "dataset_version": "1.0",
        "input_path": str(input_path),
        "bronze_path": str(tmp_path / "bronze"),
        "log_path": str(tmp_path / "logs" / "test.jsonl"),
        "max_retries": 3,
        "retry_delay_seconds": 0,
        "supported_formats": [".json", ".csv", ".txt", ".pdf", ".docx"],
    }


def read_logs(config):
    log_path = Path(config["log_path"])

    return [
        json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()
    ]


# TC01: Successful file ingestion
def test_successful_ingestion(config):
    source = Path(config["input_path"]) / "sample.json"

    source.write_text('{"employee_id": "E001"}', encoding="utf-8")

    result = run_ingestion(config, "test-run-001")

    assert result["successful"] == 1
    assert result["failed"] == 0
    assert result["skipped"] == 0

    bronze_file = Path(config["bronze_path"]) / "test-run-001" / "sample.json"

    assert bronze_file.exists()
    assert source.read_bytes() == bronze_file.read_bytes()

    metadata_file = bronze_file.with_name("sample.json.metadata.json")

    assert metadata_file.exists()

    metadata = json.loads(metadata_file.read_text(encoding="utf-8"))

    assert metadata["checksum"] == calculate_checksum(source)
    assert read_logs(config)[-1]["status"] == "SUCCESS"


# TC02: Unsupported file format
def test_unsupported_format(config):
    source = Path(config["input_path"]) / "sample.xyz"

    source.write_text("Unsupported file", encoding="utf-8")

    result = run_ingestion(config, "test-run-002")

    assert result["successful"] == 0
    assert result["skipped"] == 1
    assert read_logs(config)[-1]["status"] == "SKIPPED"


# TC03: Missing input directory
def test_missing_input_directory(config):
    config["input_path"] = str(Path(config["input_path"]) / "missing")

    with pytest.raises(FileNotFoundError):
        run_ingestion(config, "test-run-003")


# TC04: Separate snapshots for multiple runs
def test_multiple_pipeline_runs(config):
    source = Path(config["input_path"]) / "sample.txt"

    source.write_text("Sample document", encoding="utf-8")

    run_ingestion(config, "run-A")
    run_ingestion(config, "run-B")

    bronze = Path(config["bronze_path"])

    assert (bronze / "run-A" / "sample.txt").exists()
    assert (bronze / "run-B" / "sample.txt").exists()


# TC05: Checksum changes after file modification
def test_checksum_changes(config):
    source = Path(config["input_path"]) / "sample.txt"

    source.write_text("Original content", encoding="utf-8")
    original_checksum = calculate_checksum(source)

    source.write_text("Modified content", encoding="utf-8")
    modified_checksum = calculate_checksum(source)

    assert original_checksum != modified_checksum


# TC06: Temporary failure followed by success
def test_retry_then_success(config):
    source = Path(config["input_path"]) / "sample.txt"

    source.write_text("Retry test document", encoding="utf-8")

    original_copy = shutil.copy2

    with patch(
        "src.ingestion.shutil.copy2",
        side_effect=[
            OSError("Temporary I/O failure"),
            OSError("Temporary I/O failure"),
            None,
        ],
    ) as mock_copy:

        def copy_with_retry(*args, **kwargs):
            if mock_copy.call_count < 3:
                raise OSError("Temporary I/O failure")

            return original_copy(*args, **kwargs)

        mock_copy.side_effect = copy_with_retry

        result = ingest_file(source, config, "test-run-006")

    assert result is True
    assert mock_copy.call_count == 3

    statuses = [log["status"] for log in read_logs(config)]

    assert statuses == ["RETRY", "RETRY", "SUCCESS"]


# TC07: Persistent failure after all attempts
def test_retry_exhausted(config):
    source = Path(config["input_path"]) / "sample.txt"

    source.write_text("Persistent failure test", encoding="utf-8")

    with patch(
        "src.ingestion.shutil.copy2", side_effect=OSError("Persistent I/O failure")
    ) as mock_copy:

        result = ingest_file(source, config, "test-run-007")

    assert result is False
    assert mock_copy.call_count == 3

    statuses = [log["status"] for log in read_logs(config)]

    assert statuses == ["RETRY", "RETRY", "FAILED"]


# TC08: Malformed employee preserved in Bronze
def test_malformed_record_preserved(config):
    source = Path(config["input_path"]) / "employees.json"

    malformed_employee = {"employee_id": "E004", "skills": {"Python": 8}}

    source.write_text(json.dumps(malformed_employee), encoding="utf-8")

    result = run_ingestion(config, "test-run-008")

    assert result["successful"] == 1

    bronze_file = Path(config["bronze_path"]) / "test-run-008" / "employees.json"

    stored_data = json.loads(bronze_file.read_text(encoding="utf-8"))

    assert stored_data == malformed_employee


# TC09: Missing source file
def test_missing_source_file(config):
    source = Path(config["input_path"]) / "missing.json"

    result = ingest_file(source, config, "test-run-009")

    assert result is False
    assert read_logs(config)[-1]["status"] == "FAILED"
