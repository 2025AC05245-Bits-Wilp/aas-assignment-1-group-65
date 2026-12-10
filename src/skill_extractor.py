import json
import re

from pathlib import Path
from datetime import datetime, timezone

from src.audit_logger import write_audit_log

EXTRACTOR_VERSION = "1.0.0"


def load_skill_dictionary():
    dictionary_path = Path("config/skill_dictionary.json")

    return json.loads(dictionary_path.read_text(encoding="utf-8"))


def extract_skills(text, skill_dictionary):
    extracted_skills = []

    for skill, aliases in skill_dictionary["skills"].items():
        matched_terms = set()
        evidence = []

        for alias in aliases:
            pattern = r"(?<!\w)" + re.escape(alias) + r"(?!\w)"

            for match in re.finditer(pattern, text, re.IGNORECASE):
                matched_terms.add(match.group().lower())

                start = max(0, match.start() - 60)
                end = min(len(text), match.end() + 60)

                evidence.append(
                    {
                        "matched_term": match.group(),
                        "excerpt": text[start:end].strip(),
                        "start_offset": match.start(),
                        "end_offset": match.end(),
                    }
                )

        if matched_terms:
            extracted_skills.append(
                {
                    "skill": skill,
                    "matched_terms": sorted(matched_terms),
                    "evidence": evidence,
                    "extraction_method": "dictionary_matching",
                    "review_required": True,
                }
            )

    return extracted_skills


def run_skill_extraction(config, run_id):
    staging_path = Path(config["staging_path"]) / run_id

    output_path = Path("outputs/skill_extraction") / run_id

    output_path.mkdir(parents=True, exist_ok=True)

    skill_dictionary = load_skill_dictionary()

    processed = 0
    failed = 0
    total_skills = 0

    for parsed_file in sorted(staging_path.rglob("*.parsed.json")):
        try:
            record = json.loads(parsed_file.read_text(encoding="utf-8"))

            if record["content_type"] != "unstructured":
                continue

            skills = extract_skills(record["content"], skill_dictionary)

            result = {
                "run_id": run_id,
                "source_file": record["source_file"],
                "source_checksum": record["source_checksum"],
                "dataset_version": record["dataset_version"],
                "parser_version": record["parser_version"],
                "extractor_version": EXTRACTOR_VERSION,
                "dictionary_version": skill_dictionary["version"],
                "extracted_at": datetime.now(timezone.utc).isoformat(),
                "skills": skills,
            }

            destination = output_path / record["source_file"]

            destination = destination.with_name(destination.name + ".skills.json")

            destination.parent.mkdir(parents=True, exist_ok=True)

            destination.write_text(
                json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
            )

            processed += 1
            total_skills += len(skills)

            write_audit_log(
                config["log_path"],
                "SKILL_EXTRACTION",
                "SUCCESS",
                run_id=run_id,
                source_file=record["source_file"],
                skill_count=len(skills),
            )

        except Exception as error:
            failed += 1

            write_audit_log(
                config["log_path"],
                "SKILL_EXTRACTION",
                "FAILED",
                run_id=run_id,
                source_file=str(parsed_file),
                error_type=type(error).__name__,
            )

    return {
        "documents_processed": processed,
        "skills_extracted": total_skills,
        "failed": failed,
    }
