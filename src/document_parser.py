import json
import csv

from pathlib import Path
from datetime import datetime, timezone

from pypdf import PdfReader
from docx import Document

from src.audit_logger import write_audit_log

PARSER_VERSION = "1.0.0"


def parse_file(file_path):
    file_path = Path(file_path)
    extension = file_path.suffix.lower()

    if extension == ".json":
        return {
            "content_type": "structured",
            "content": json.loads(file_path.read_text(encoding="utf-8")),
        }

    if extension == ".csv":
        with file_path.open("r", encoding="utf-8-sig", newline="") as file:
            records = list(csv.DictReader(file))

        return {"content_type": "structured", "content": records}

    if extension == ".txt":
        return {
            "content_type": "unstructured",
            "content": file_path.read_text(encoding="utf-8"),
        }

    if extension == ".pdf":
        reader = PdfReader(file_path)

        text = "\n".join(page.extract_text() or "" for page in reader.pages)

        if not text.strip():
            raise ValueError("PDF does not contain extractable text")

        return {"content_type": "unstructured", "content": text}

    if extension == ".docx":
        document = Document(file_path)

        paragraphs = [paragraph.text for paragraph in document.paragraphs]

        for table in document.tables:
            for row in table.rows:
                paragraphs.append(" | ".join(cell.text for cell in row.cells))

        return {"content_type": "unstructured", "content": "\n".join(paragraphs)}

    raise ValueError(f"Unsupported format: {extension}")


def run_document_parsing(config, run_id):
    bronze_path = Path(config["bronze_path"]) / run_id

    staging_path = Path(config["staging_path"]) / run_id

    successful = 0
    failed = 0

    for metadata_file in sorted(bronze_path.rglob("*.metadata.json")):
        try:
            metadata = json.loads(metadata_file.read_text(encoding="utf-8"))

            source_file = Path(metadata["bronze_file"])

            parsed = parse_file(source_file)

            parsed_record = {
                "run_id": run_id,
                "source_file": metadata["source_file"],
                "source_checksum": metadata["checksum"],
                "dataset_version": metadata["dataset_version"],
                "ingested_at": metadata["ingested_at"],
                "parser_version": PARSER_VERSION,
                "parsed_at": datetime.now(timezone.utc).isoformat(),
                **parsed,
            }

            output_path = staging_path / metadata["source_file"]

            output_path = output_path.with_name(output_path.name + ".parsed.json")

            output_path.parent.mkdir(parents=True, exist_ok=True)

            output_path.write_text(
                json.dumps(parsed_record, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

            successful += 1

            write_audit_log(
                config["log_path"],
                "DOCUMENT_PARSING",
                "SUCCESS",
                run_id=run_id,
                source_file=metadata["source_file"],
            )

        except Exception as error:
            failed += 1

            write_audit_log(
                config["log_path"],
                "DOCUMENT_PARSING",
                "FAILED",
                run_id=run_id,
                source_file=str(metadata_file),
                error_type=type(error).__name__,
            )

    return {"successful": successful, "failed": failed}
