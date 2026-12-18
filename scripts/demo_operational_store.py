from src.operational_store import (
    initialize_operational_store,
    upsert_employee,
    list_employees,
)


def main():
    db_path = "outputs/storage_demo/operational.db"

    initialize_operational_store(db_path)

    employees = [
        {
            "employee_id": "E001",
            "journey": "onboarding",
            "target_role": "Frontend Developer",
        },
        {
            "employee_id": "E002",
            "journey": "promotion",
            "target_role": "Technical Lead",
        },
        {
            "employee_id": "E003",
            "journey": "poc_shift",
            "target_role": "AI Document Retrieval PoC",
        },
    ]

    for employee in employees:
        upsert_employee(db_path, employee)

    print("\nOperational Database")
    print("--------------------")

    for employee in list_employees(db_path):
        print(employee)


if __name__ == "__main__":
    main()
