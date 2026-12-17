"""Minimal quality gate in front of the feature pipeline (full gate = Task 3).
Records failing any check are quarantined: no features are computed or stored for them."""
import re

PII = {"PAN": r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", "AADHAAR": r"\b\d{4}\s?\d{4}\s?\d{4}\b",
       "PHONE": r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b", "EMAIL": r"[\w.+-]+@[\w-]+\.[\w.]+"}


def _walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k != "labels": yield from _walk(v)
    elif isinstance(o, list):
        for v in o: yield from _walk(v)
    elif isinstance(o, str):
        yield o


def validate(rec: dict) -> list[str]:
    errs = []
    jd = rec.get("jd") or rec.get("target_role") or rec.get("brief") or {}
    if not jd.get("jd_version"):
        errs.append("MISSING_JD_VERSION")
    if not rec.get("schedule"):
        errs.append("MISSING_SCHEDULE_FEED")
    iv = rec.get("interview")
    if iv and iv.get("recommendation") == "no_hire" and iv.get("overall_score", 0) >= 4:
        errs.append("CONTRADICTORY_INTERVIEW_FEEDBACK")
    text = " ".join(_walk({k: v for k, v in rec.items()}))
    for name, rx in PII.items():
        if re.search(rx, text):
            errs.append(f"PII_DETECTED:{name}")
    return errs
