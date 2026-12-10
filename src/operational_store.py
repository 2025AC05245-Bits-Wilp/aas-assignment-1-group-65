import sqlite3

from pathlib import Path
from contextlib import contextmanager


@contextmanager
def get_connection(db_path):
    connection = sqlite3.connect(str(db_path))

    connection.execute("PRAGMA foreign_keys = ON")
    connection.row_factory = sqlite3.Row

    try:
        yield connection
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def initialize_operational_store(db_path):
    db_path = Path(db_path)

    db_path.parent.mkdir(parents=True, exist_ok=True)

    with get_connection(db_path) as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS employees (
                employee_id TEXT PRIMARY KEY,
                journey TEXT NOT NULL,
                target_role TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS learning_plans (
                plan_id TEXT PRIMARY KEY,
                employee_id TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (employee_id)
                    REFERENCES employees(employee_id)
            );

            CREATE TABLE IF NOT EXISTS plan_modules (
                plan_id TEXT NOT NULL,
                module_id TEXT NOT NULL,
                planned_week INTEGER,
                completion_status TEXT NOT NULL,
                PRIMARY KEY (plan_id, module_id),
                FOREIGN KEY (plan_id)
                    REFERENCES learning_plans(plan_id)
            );

            CREATE TABLE IF NOT EXISTS plan_versions (
                plan_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (plan_id, version),
                FOREIGN KEY (plan_id)
                    REFERENCES learning_plans(plan_id)
            );

            CREATE TABLE IF NOT EXISTS schedule_events (
                event_id TEXT PRIMARY KEY,
                employee_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                start_week INTEGER NOT NULL,
                end_week INTEGER NOT NULL,
                updated_weekly_hours REAL NOT NULL,
                FOREIGN KEY (employee_id)
                    REFERENCES employees(employee_id)
            );
        """)


def upsert_employee(db_path, employee):
    with get_connection(db_path) as connection:
        connection.execute(
            """
            INSERT INTO employees (
                employee_id,
                journey,
                target_role
            )
            VALUES (?, ?, ?)
            ON CONFLICT(employee_id)
            DO UPDATE SET
                journey = excluded.journey,
                target_role = excluded.target_role
        """,
            (employee["employee_id"], employee["journey"], employee["target_role"]),
        )


def list_employees(db_path):
    with get_connection(db_path) as connection:
        rows = connection.execute("""
            SELECT *
            FROM employees
            ORDER BY employee_id
        """).fetchall()

        return [dict(row) for row in rows]
