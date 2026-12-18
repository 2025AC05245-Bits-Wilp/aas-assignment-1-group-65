from src.warehouse import initialize_warehouse, load_competencies, get_skill_gap_summary


def main():
    db_path = "outputs/storage_demo/warehouse.duckdb"

    parquet_path = (
        "outputs/storage_demo/silver/" "storage-demo/employee_competencies.parquet"
    )

    initialize_warehouse(db_path)

    load_competencies(parquet_path, db_path, "storage-demo")

    result = get_skill_gap_summary(db_path, "storage-demo")

    print("\nOLAP Skill Gap Summary")
    print("----------------------")
    print(result)


if __name__ == "__main__":
    main()
