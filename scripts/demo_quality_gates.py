import io
import json

from contextlib import redirect_stdout
from pathlib import Path
from uuid import uuid4

from src.ingestion import run_ingestion
from src.document_parser import run_document_parsing
from src.quality_gates import run_quality_gates
from src.storage import read_silver_table
from src.access_control import AccessDenied, filter_for_role, load_policy


def section(title):
    print(f"\n{title}\n{'=' * len(title)}")


def main():
    config = json.loads(Path("config/pipeline_config.json").read_text(encoding="utf-8"))

    demo_root = Path("outputs/quality_demo")
    for key in ["bronze_path", "staging_path", "silver_path", "quarantine_path", "quality_report_path"]:
        config[key] = str(demo_root / key.replace("_path", ""))
    config["log_path"] = str(demo_root / "quality_demo.jsonl")

    run_id = f"quality-demo-{uuid4().hex[:8]}"

    # The stages print every audit event; keep the demo output readable.
    with redirect_stdout(io.StringIO()):
        run_ingestion(config, run_id)
        run_document_parsing(config, run_id)
        result = run_quality_gates(config, run_id)

    report = json.loads(
        (Path(config["quality_report_path"]) / run_id / "quality_report.json").read_text(encoding="utf-8")
    )

    section("1. Quality gate summary")
    for key, value in result.items():
        print(f"{key:22}: {value}")

    section("2. Pass vs quarantine by dataset")
    print(f"{'dataset':20} {'passed':>6} {'quarantined':>11}")
    for dataset, details in report["datasets"].items():
        print(f"{dataset:20} {details['passed']:>6} {len(details['quarantined']):>11}")

    section("3. Quarantined records and routing")
    for path in sorted((Path(config["quarantine_path"]) / run_id).glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            print(f"\n[{row['dataset']}] {row['record_key']}  ->  routed to {row['routed_to']}")
            for reason in row["reasons"]:
                print(f"   {reason['severity']:7} {reason['code']:30} {reason['message']}")

    section("4. Privacy scrubbing (Silver copy of a Week-1 note)")
    documents = read_silver_table(Path(config["silver_path"]) / run_id / "documents.parquet")
    note = documents[documents["source_file"].str.contains("week1_notes")].iloc[0]
    print(note["content_masked"][:320])
    employees = read_silver_table(Path(config["silver_path"]) / run_id / "employees.parquet")
    print("\nSilver employees columns:", ", ".join(employees.columns))
    print("employee_name / email present in Silver:", any(c in employees.columns for c in ["employee_name", "email"]))

    section("5. Role-based access (DPDP need-to-know)")
    policy = load_policy(config["rbac_policy_path"])
    availability = read_silver_table(Path(config["silver_path"]) / run_id / "availability.parquet").to_dict("records")
    interview = read_silver_table(Path(config["silver_path"]) / run_id / "interview_feedback.parquet").to_dict("records")

    checks = [
        ("employee E001", "employee", "availability", availability, "E001"),
        ("reporting_manager", "reporting_manager", "availability", availability, None),
        ("hr_admin", "hr_admin", "availability", availability, None),
        ("reporting_manager", "reporting_manager", "interview_feedback", interview, None),
        ("ld_partner", "ld_partner", "interview_feedback", interview, None),
        ("sme_assessor", "sme_assessor", "leave_and_shifts", [], None),
    ]

    for label, role, dataset, records, requester in checks:
        try:
            with redirect_stdout(io.StringIO()):
                rows = filter_for_role(records, dataset, role, policy, config["log_path"], requester_id=requester)
            fields = sorted(rows[0]) if rows else []
            visible = [
                f for f in fields
                if not f.startswith("quality_") and f not in {"run_id", "privacy_version", "review_required"}
            ]
            print(f"GRANTED {label:20} {dataset:20} rows={len(rows)} fields={visible[:6]}")
        except AccessDenied:
            print(f"DENIED  {label:20} {dataset:20}")

    print(f"\nSilver:     {config['silver_path']}/{run_id}")
    print(f"Quarantine: {config['quarantine_path']}/{run_id}")
    print(f"Audit log:  {config['log_path']}")


if __name__ == "__main__":
    main()
