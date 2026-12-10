import json
from pathlib import Path
from datetime import datetime, timezone


def write_audit_log(log_path, event, status, **details):
    log_file = Path(log_path)

    log_file.parent.mkdir(parents=True, exist_ok=True)

    log_record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "status": status,
        **details,
    }

    with log_file.open("a", encoding="utf-8") as file:
        file.write(json.dumps(log_record) + "\n")

    print(json.dumps(log_record))
