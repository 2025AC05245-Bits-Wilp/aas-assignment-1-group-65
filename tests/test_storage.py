import pytest

from src.storage import write_silver_table, read_silver_table

from src.warehouse import initialize_warehouse, load_competencies, get_skill_gap_summary

from src.operational_store import (
    initialize_operational_store,
    upsert_employee,
    list_employees,
)

from src.vector_store import build_vector_store, search_documents


def test_silver_write_and_read(tmp_path):
    config = {
        "silver_path": str(tmp_path / "silver"),
        "log_path": str(tmp_path / "test.jsonl"),
    }

    records = [
        {
            "employee_id": "E001",
            "skill": "React",
            "current_level": 3,
            "required_level": 4,
        }
    ]

    output = write_silver_table(records, "competencies", config, "test-run", "PASSED")

    result = read_silver_table(output)

    assert len(result) == 1
    assert result.iloc[0]["skill"] == "React"


def test_unvalidated_silver_write(tmp_path):
    config = {
        "silver_path": str(tmp_path / "silver"),
        "log_path": str(tmp_path / "test.jsonl"),
    }

    with pytest.raises(ValueError):
        write_silver_table(
            [{"employee_id": "E004"}], "employees", config, "test-run", "FAILED"
        )


def test_duckdb_warehouse(tmp_path):
    config = {
        "silver_path": str(tmp_path / "silver"),
        "log_path": str(tmp_path / "test.jsonl"),
    }

    records = [
        {
            "employee_id": "E001",
            "skill": "React",
            "current_level": 3,
            "required_level": 4,
        }
    ]

    parquet_path = write_silver_table(
        records, "competencies", config, "test-run", "PASSED"
    )

    db_path = tmp_path / "warehouse.duckdb"

    initialize_warehouse(db_path)

    load_competencies(parquet_path, db_path, "test-run")

    result = get_skill_gap_summary(db_path, "test-run")

    assert result.iloc[0]["total_skill_gap"] == 1


def test_sqlite_operational_store(tmp_path):
    db_path = tmp_path / "operational.db"

    initialize_operational_store(db_path)

    employee = {
        "employee_id": "E001",
        "journey": "onboarding",
        "target_role": "Frontend Developer",
    }

    upsert_employee(db_path, employee)
    upsert_employee(db_path, employee)

    employees = list_employees(db_path)

    assert len(employees) == 1
    assert employees[0]["employee_id"] == "E001"


def test_vector_retrieval(tmp_path):
    storage_path = tmp_path / "vectors"

    documents = [
        {
            "document_id": "KT001",
            "text": "Deployment and rollback procedures",
            "source": "cicd_guide",
            "version": "1.0",
        },
        {
            "document_id": "KT002",
            "text": "Python programming and functions",
            "source": "python_guide",
            "version": "1.0",
        },
    ]

    count = build_vector_store(documents, storage_path)

    assert count == 2

    results = search_documents("rollback procedures", storage_path)

    assert results[0]["document_id"] == "KT001"
