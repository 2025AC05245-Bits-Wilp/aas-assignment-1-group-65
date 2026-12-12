import copy
import re

PRIVACY_VERSION = "1.0.0"


def compile_patterns(pii_rules):
    return {
        label: re.compile(pattern)
        for label, pattern in pii_rules.get("patterns", {}).items()
    }


def detect_pii_in_text(text, compiled_patterns):
    findings = []

    for label, pattern in compiled_patterns.items():
        for match in pattern.finditer(text):
            findings.append(
                {"pii_type": label, "start_offset": match.start(), "end_offset": match.end()}
            )

    return findings


def mask_text(text, compiled_patterns, known_names=None):
    """Replace PII in free text with typed placeholders.

    known_names maps a person's name to their employee ID so that names
    in unstructured documents become a stable pseudonym such as [NAME:E001].
    """
    masked = text
    counts = {}

    for name, employee_id in sorted(
        (known_names or {}).items(), key=lambda item: len(item[0]), reverse=True
    ):
        pattern = re.compile(re.escape(name), re.IGNORECASE)
        masked, replaced = pattern.subn(f"[NAME:{employee_id}]", masked)

        if replaced:
            counts["NAME"] = counts.get("NAME", 0) + replaced

    for label, pattern in compiled_patterns.items():
        masked, replaced = pattern.subn(f"[{label}_REDACTED]", masked)

        if replaced:
            counts[label] = counts.get(label, 0) + replaced

    return masked, counts


def scrub_record(record, pii_rules, compiled_patterns):
    """Remove direct identifiers and mask PII inside string values.

    Returns the scrubbed copy and a list of findings for the audit log.
    The original record is never modified.
    """
    scrubbed = copy.deepcopy(record)
    findings = []

    for field in pii_rules.get("drop_fields", []):
        if field in scrubbed:
            scrubbed.pop(field)
            findings.append({"field": field, "action": "DROPPED"})

    def walk(value, path):
        if isinstance(value, str):
            masked, counts = mask_text(value, compiled_patterns)

            for pii_type, count in counts.items():
                findings.append(
                    {"field": path, "pii_type": pii_type, "count": count, "action": "MASKED"}
                )

            return masked

        if isinstance(value, dict):
            return {key: walk(item, f"{path}.{key}" if path else key) for key, item in value.items()}

        if isinstance(value, list):
            return [walk(item, f"{path}[{index}]") for index, item in enumerate(value)]

        return value

    return walk(scrubbed, ""), findings
