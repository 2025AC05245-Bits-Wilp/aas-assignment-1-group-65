import json

from pathlib import Path

from src.audit_logger import write_audit_log


class AccessDenied(PermissionError):
    pass


def load_policy(policy_path="config/rbac_policy.json"):
    return json.loads(Path(policy_path).read_text(encoding="utf-8"))


def filter_for_role(records, dataset, role, policy, log_path, requester_id=None):
    """Return only the records and fields this role may see.

    Every request is written to the audit log. A role with no grant for the
    dataset gets AccessDenied, which is also logged.
    """
    grant = policy["roles"].get(role, {}).get(dataset)

    if grant is None:
        write_audit_log(
            log_path, "DATA_ACCESS", "DENIED", role=role, dataset=dataset, requester_id=requester_id,
            reason="No grant for this role and dataset",
        )
        raise AccessDenied(f"Role '{role}' cannot access '{dataset}'")

    if grant["scope"] == "self":
        if not requester_id:
            write_audit_log(
                log_path, "DATA_ACCESS", "DENIED", role=role, dataset=dataset,
                reason="Self-scoped access needs a requester_id",
            )
            raise AccessDenied("Self-scoped access needs a requester_id")

        records = [record for record in records if record.get("employee_id") == requester_id]

    if grant["fields"] != "*":
        allowed = set(grant["fields"])
        records = [{key: value for key, value in record.items() if key in allowed} for record in records]

    write_audit_log(
        log_path, "DATA_ACCESS", "GRANTED", role=role, dataset=dataset, requester_id=requester_id,
        record_count=len(records),
    )

    return records
