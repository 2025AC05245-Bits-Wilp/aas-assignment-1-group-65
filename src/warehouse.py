import duckdb

from pathlib import Path


def initialize_warehouse(db_path):
    db_path = Path(db_path)

    db_path.parent.mkdir(parents=True, exist_ok=True)

    with duckdb.connect(str(db_path)) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS
            fact_employee_competency (
                run_id VARCHAR,
                employee_id VARCHAR,
                skill VARCHAR,
                current_level INTEGER,
                required_level INTEGER,
                PRIMARY KEY (
                    run_id,
                    employee_id,
                    skill
                )
            )
        """)


def load_competencies(parquet_path, db_path, run_id):
    with duckdb.connect(str(db_path)) as connection:
        connection.execute("BEGIN TRANSACTION")

        try:
            connection.execute(
                """
                DELETE FROM fact_employee_competency
                WHERE run_id = ?
            """,
                [run_id],
            )

            connection.execute(
                """
                INSERT INTO fact_employee_competency
                SELECT
                    ?,
                    employee_id,
                    skill,
                    current_level,
                    required_level
                FROM read_parquet(?)
            """,
                [run_id, str(parquet_path)],
            )

            connection.execute("COMMIT")

        except Exception:
            connection.execute("ROLLBACK")
            raise


def get_skill_gap_summary(db_path, run_id):
    with duckdb.connect(str(db_path)) as connection:
        return connection.execute(
            """
            SELECT
                employee_id,
                SUM(
                    GREATEST(
                        required_level - current_level,
                        0
                    )
                ) AS total_skill_gap
            FROM fact_employee_competency
            WHERE run_id = ?
            GROUP BY employee_id
            ORDER BY employee_id
        """,
            [run_id],
        ).fetchdf()
