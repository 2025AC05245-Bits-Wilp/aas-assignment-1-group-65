import re

import pandas as pd

from pathlib import Path

from src.audit_logger import write_audit_log


def write_silver_table(records, table_name, config, run_id, validation_status):
    if validation_status != "PASSED":
        raise ValueError("Only validated records can enter Silver")

    if not records:
        raise ValueError("No records available for Silver storage")

    if not re.fullmatch(r"[a-zA-Z0-9_-]+", table_name):
        raise ValueError("Invalid table name")

    silver_path = Path(config["silver_path"]) / run_id

    silver_path.mkdir(parents=True, exist_ok=True)

    output_file = silver_path / f"{table_name}.parquet"

    dataframe = pd.DataFrame(records)

    dataframe.to_parquet(output_file, index=False, engine="pyarrow")

    write_audit_log(
        config["log_path"],
        "SILVER_WRITE",
        "SUCCESS",
        run_id=run_id,
        table_name=table_name,
        record_count=len(dataframe),
    )

    return output_file


def read_silver_table(file_path):
    return pd.read_parquet(file_path)
