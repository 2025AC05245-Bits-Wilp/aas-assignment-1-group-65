import hashlib
import json
import shutil
import time

from pathlib import Path
from datetime import datetime, timezone

from src.audit_logger import write_audit_log


def calculate_checksum(file_path):
    return hashlib.sha256(file_path.read_bytes()).hexdigest()


def ingest_file(source, config, run_id):
    input_path = Path(config["input_path"])

    relative_path = source.relative_to(input_path)

    bronze_path = Path(config["bronze_path"]) / run_id / relative_path

    bronze_path.parent.mkdir(parents=True, exist_ok=True)

    for attempt in range(1, config["max_retries"] + 1):
        try:
            checksum = calculate_checksum(source)

            shutil.copy2(source, bronze_path)

            if calculate_checksum(bronze_path) != checksum:
                raise OSError("Checksum verification failed")

            metadata = {
                "run_id": run_id,
                "source_file": str(relative_path),
                "bronze_file": str(bronze_path),
                "file_format": source.suffix.lower(),
                "checksum": checksum,
                "dataset_version": config["dataset_version"],
                "pipeline_version": config["pipeline_version"],
                "ingested_at": datetime.now(timezone.utc).isoformat(),
            }

            metadata_path = bronze_path.with_name(bronze_path.name + ".metadata.json")

            metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")

            write_audit_log(
                config["log_path"],
                "FILE_INGESTION",
                "SUCCESS",
                run_id=run_id,
                source_file=str(relative_path),
                attempt=attempt,
                checksum=checksum,
            )

            return True

        except (FileNotFoundError, PermissionError) as error:
            write_audit_log(
                config["log_path"],
                "FILE_INGESTION",
                "FAILED",
                run_id=run_id,
                source_file=str(relative_path),
                error_type=type(error).__name__,
                attempt=attempt,
            )

            return False

        except OSError as error:
            is_final_attempt = attempt == config["max_retries"]

            write_audit_log(
                config["log_path"],
                "FILE_INGESTION",
                "FAILED" if is_final_attempt else "RETRY",
                run_id=run_id,
                source_file=str(relative_path),
                error_type=type(error).__name__,
                attempt=attempt,
            )

            if not is_final_attempt:
                time.sleep(config["retry_delay_seconds"])

    return False


def run_ingestion(config, run_id):
    input_path = Path(config["input_path"])

    if not input_path.is_dir():
        raise FileNotFoundError("Input directory is missing")

    successful = 0
    failed = 0
    skipped = 0

    for source in sorted(input_path.rglob("*")):
        if not source.is_file():
            continue

        if source.suffix.lower() not in config["supported_formats"]:
            skipped += 1

            write_audit_log(
                config["log_path"],
                "FILE_INGESTION",
                "SKIPPED",
                run_id=run_id,
                source_file=str(source),
                reason="Unsupported file format",
            )

            continue

        result = ingest_file(source, config, run_id)

        if result:
            successful += 1
        else:
            failed += 1

    return {"successful": successful, "failed": failed, "skipped": skipped}
