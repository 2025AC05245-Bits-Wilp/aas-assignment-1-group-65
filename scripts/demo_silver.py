import json

from pathlib import Path

from src.storage import write_silver_table, read_silver_table


def main():
    config = json.loads(Path("config/pipeline_config.json").read_text())

    config["silver_path"] = "outputs/storage_demo/silver"
    config["log_path"] = "outputs/storage_demo/demo.jsonl"

    demo_records = [
        {
            "employee_id": "E001",
            "skill": "JavaScript",
            "current_level": 4,
            "required_level": 4,
        },
        {
            "employee_id": "E001",
            "skill": "TypeScript",
            "current_level": 1,
            "required_level": 3,
        },
        {
            "employee_id": "E002",
            "skill": "System Design",
            "current_level": 2,
            "required_level": 4,
        },
        {
            "employee_id": "E003",
            "skill": "Python",
            "current_level": 1,
            "required_level": 3,
        },
    ]

    output_file = write_silver_table(
        records=demo_records,
        table_name="employee_competencies",
        config=config,
        run_id="storage-demo",
        validation_status="PASSED",
    )

    print("\nSilver Storage Demonstration")
    print("----------------------------")

    print(read_silver_table(output_file))

    print(f"\nFile created: {output_file}")


if __name__ == "__main__":
    main()
