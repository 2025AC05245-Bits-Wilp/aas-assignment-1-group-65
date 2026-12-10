import json
from pathlib import Path
from uuid import uuid4

from src.ingestion import run_ingestion
from src.audit_logger import write_audit_log
from src.document_parser import run_document_parsing
from src.skill_extractor import run_skill_extraction
from src.reconciliation import run_reconciliation


def main():
    config_path = Path("config/pipeline_config.json")

    with config_path.open("r", encoding="utf-8") as file:
        config = json.load(file)

    run_id = str(uuid4())

    write_audit_log(config["log_path"], "PIPELINE_STARTED", "SUCCESS", run_id=run_id)

    try:
        # Stage 1: Data ingestion
        result = run_ingestion(config, run_id)

        print("\nIngestion Summary")
        print("-----------------")

        for key, value in result.items():
            print(f"{key}: {value}")

        # Stage 2: Document parsing
        parsing_result = run_document_parsing(config, run_id)

        print("\nDocument Parsing Summary")
        print("------------------------")

        for key, value in parsing_result.items():
            print(f"{key}: {value}")

        # Stage 3: Skill extraction
        extraction_result = run_skill_extraction(config, run_id)

        print("\nSkill Extraction Summary")
        print("------------------------")

        for key, value in extraction_result.items():
            print(f"{key}: {value}")

        # Stage 4: Reconciliation
        reconciliation_result = run_reconciliation(config, run_id)

        print("\nReconciliation Summary")
        print("----------------------")

        for key, value in reconciliation_result.items():
            print(f"{key}: {value}")

        # Determine overall pipeline status
        status = (
            "PARTIAL_FAILURE"
            if (
                result["failed"] > 0
                or parsing_result["failed"] > 0
                or extraction_result["failed"] > 0
                or reconciliation_result["failed"] > 0
            )
            else "SUCCESS"
        )

        # Record pipeline completion
        write_audit_log(
            config["log_path"],
            "PIPELINE_COMPLETED",
            status,
            run_id=run_id,
            parsing_summary=parsing_result,
            extraction_summary=extraction_result,
            reconciliation_summary=reconciliation_result,
            **result,
        )

        print("\nPipeline Status:", status)
        print("Run ID:", run_id)

    except Exception as error:
        write_audit_log(
            config["log_path"],
            "PIPELINE_FAILED",
            "FAILED",
            run_id=run_id,
            error_type=type(error).__name__,
        )

        raise


if __name__ == "__main__":
    main()
