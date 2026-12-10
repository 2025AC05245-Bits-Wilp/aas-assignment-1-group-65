import json
from pathlib import Path
from uuid import uuid4

from src.ingestion import run_ingestion
from src.audit_logger import write_audit_log


def main():
    config_path = Path("config/pipeline_config.json")

    with config_path.open("r", encoding="utf-8") as file:
        config = json.load(file)

    run_id = str(uuid4())

    write_audit_log(config["log_path"], "PIPELINE_STARTED", "SUCCESS", run_id=run_id)

    try:
        result = run_ingestion(config, run_id)

        status = "PARTIAL_FAILURE" if result["failed"] > 0 else "SUCCESS"

        write_audit_log(
            config["log_path"], "PIPELINE_COMPLETED", status, run_id=run_id, **result
        )

        print("\nIngestion Summary")
        print("-----------------")

        for key, value in result.items():
            print(f"{key}: {value}")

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
