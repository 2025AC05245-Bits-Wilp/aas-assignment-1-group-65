import json

from pathlib import Path
from uuid import uuid4

from src.ingestion import run_ingestion
from src.document_parser import run_document_parsing
from src.skill_extractor import run_skill_extraction
from src.reconciliation import run_reconciliation
from src.quality_gates import run_quality_gates
from src.audit_logger import write_audit_log


def print_summary(title, result):
    print(f"\n{title}")
    print("-" * len(title))

    for key, value in result.items():
        print(f"{key}: {value}")


def main():
    config = json.loads(Path("config/pipeline_config.json").read_text(encoding="utf-8"))

    run_id = str(uuid4())

    write_audit_log(config["log_path"], "PIPELINE_STARTED", "SUCCESS", run_id=run_id)

    try:
        ingestion_result = run_ingestion(config, run_id)

        parsing_result = run_document_parsing(config, run_id)

        extraction_result = run_skill_extraction(config, run_id)

        reconciliation_result = run_reconciliation(config, run_id)

        quality_result = run_quality_gates(config, run_id)

        summaries = {
            "ingestion": ingestion_result,
            "parsing": parsing_result,
            "extraction": extraction_result,
            "reconciliation": reconciliation_result,
            "quality_gates": quality_result,
        }

        has_failure = any(
            summary.get("failed", 0) > 0 for summary in summaries.values()
        )

        status = "PARTIAL_FAILURE" if has_failure else "SUCCESS"

        for stage, summary in summaries.items():
            print_summary(f"{stage.title()} Summary", summary)

        write_audit_log(
            config["log_path"],
            "PIPELINE_COMPLETED",
            status,
            run_id=run_id,
            stage_summaries=summaries,
        )

        print("\nPipeline Status:", status)
        print("Run ID:", run_id)

        print(
            f"Quality gates: {quality_result['passed']} passed, "
            f"{quality_result['passed_with_fallback']} passed with fallback, "
            f"{quality_result['quarantined']} quarantined"
        )
        print(f"Silver tables: {config['silver_path']}/{run_id}")
        print(f"Quarantine:    {config['quarantine_path']}/{run_id}")

        return 1 if has_failure else 0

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
    raise SystemExit(main())
