"""Load processed runs into Snowflake.

With SNOWFLAKE_ACCOUNT set this talks to Snowflake. Without it the same
connector calls and the same SQL go to fakesnow, an emulator on DuckDB, so the
pipeline runs end to end without an account.
"""

import os
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import snowflake.connector

from .diagnose import Event
from .evaluate import match
from .storage import Store

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
TABLES = {  # Table name -> folder of Parquet files, one or more per robot.
    "TELEMETRY": "processed/telemetry",
    "DIAGNOSTIC_WINDOWS": "processed/windows",
    "RUNS": "processed/tables/runs",
    "FAILURES": "processed/tables/failures",
    "DATA_QUALITY_ISSUES": "processed/tables/data_quality_issues",
    "INJECTED_FAULTS": "processed/tables/injected_faults",
}
COLUMNS = {
    "failures": ["failure_id", "run_id", "joint", "mode", "start_s", "end_s", "peak", "threshold"]
    + ["detector", "confidence", "is_true_positive"],
    "data_quality_issues": ["run_id", "check_name", "column_name", "value", "at_s", "action"],
    "injected_faults": ["run_id", "joint", "mode", "start_s", "end_s", "severity", "is_detected"],
}


def is_live() -> bool:
    return bool(os.environ.get("SNOWFLAKE_ACCOUNT"))


@contextmanager
def connect(local_dir: str = "data/warehouse"):
    if is_live():
        env = os.environ
        connection = snowflake.connector.connect(
            account=env["SNOWFLAKE_ACCOUNT"],
            user=env["SNOWFLAKE_USER"],
            private_key_file=env["SNOWFLAKE_PRIVATE_KEY_FILE"],
            role=env.get("SNOWFLAKE_ROLE", "FLEETSCOPE_LOADER"),
            warehouse=env.get("SNOWFLAKE_WAREHOUSE", "FLEETSCOPE_WH"),
            database=env.get("SNOWFLAKE_DATABASE", "FLEETSCOPE"),
            schema=env.get("SNOWFLAKE_SCHEMA", "CORE"),
        )
        try:
            yield connection
        finally:
            connection.close()
        return

    import fakesnow

    Path(local_dir).mkdir(parents=True, exist_ok=True)
    with fakesnow.patch(db_path=local_dir):
        connection = snowflake.connector.connect(database="FLEETSCOPE", schema="CORE")
        try:
            yield connection
        finally:
            connection.close()


def run_script(connection, name: str) -> None:
    text = (SQL_DIR / name).read_text()
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))
    for statement in filter(str.strip, code.split(";")):
        connection.cursor().execute(statement)


def query(connection, sql: str, params=None) -> pd.DataFrame:
    cursor = connection.cursor()
    cursor.execute(sql, params)
    names = [c[0].lower() for c in cursor.description]
    return pd.DataFrame(cursor.fetchall(), columns=names)


def build_tables(root: str, robot_id: str) -> None:
    """Flatten one robot's JSON results into Parquet files that COPY INTO can read."""
    store = Store(root)
    rows = {"runs": [], "failures": [], "data_quality_issues": [], "injected_faults": []}
    for run_id in (r for r in store.run_ids() if r.startswith(f"{robot_id}-")):
        meta = store.read_json("metadata", run_id)
        telemetry = store.path("processed", "telemetry", f"{run_id}.parquet")
        valid = store.read_parquet(telemetry)["is_valid"]
        started = pd.Timestamp(meta["started_at"]).tz_localize(None).as_unit("us")
        rows["runs"].append(meta | {"started_at": started, "coverage": float(valid.mean())})

        for issue in store.read_json("processed/issues", run_id)["issues"]:
            row = {"check_name": issue["check"], "column_name": issue["column"]}
            row |= {k: issue[k] for k in ("value", "at_s", "action")}
            rows["data_quality_issues"].append(row | {"run_id": run_id})

        events = [Event(**e) for e in store.read_json("processed/events", run_id)["events"]]
        for event, fault in match(events, store.read_json("ground_truth", run_id)["faults"]):
            if event:
                key = f"{run_id}-J{event.joint}-{event.mode}-{int(event.start_s * 1000)}"
                hit = {"failure_id": key, "is_true_positive": fault is not None}
                rows["failures"].append(vars(event) | hit)
            if fault:
                hit = {"run_id": run_id, "is_detected": event is not None}
                rows["injected_faults"].append(fault | hit)

    for name, records in rows.items():
        path = store.path("processed", "tables", name, f"{robot_id}.parquet")
        if records:
            store.write_parquet(path, pd.DataFrame(records, columns=COLUMNS.get(name)))
        elif store.fs.exists(path):
            store.fs.rm(path)


def load_robot(connection, root: str, robot_id: str) -> dict[str, int]:
    """Replace everything the warehouse holds for one robot."""
    store = Store(root)
    remote = "gs" in store.fs.protocol
    counts = {}
    for table, folder in TABLES.items():
        files = store.fs.glob(store.path(folder, f"{robot_id}*.parquet"))
        cursor = connection.cursor()
        if remote:  # The external stage FLEETSCOPE_GCS points at the store root.
            source = f"@FLEETSCOPE_GCS/{folder}/{robot_id}"  # A prefix, not a folder.
        else:
            source = f"@FLEETSCOPE_LOAD/{table}/{robot_id}/"
            cursor.execute("CREATE OR REPLACE TEMPORARY STAGE FLEETSCOPE_LOAD")
            for file in files:
                cursor.execute(f"PUT 'file://{file}' {source} AUTO_COMPRESS=FALSE OVERWRITE=TRUE")
        cursor.execute("BEGIN")
        try:
            cursor.execute(f"DELETE FROM {table} WHERE run_id LIKE %s", (f"{robot_id}-%",))
            if files:
                cursor.execute(
                    f"COPY INTO {table} FROM {source} "
                    "FILE_FORMAT = (TYPE = PARQUET USE_LOGICAL_TYPE = TRUE) "
                    "MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE FORCE = TRUE"
                )
            cursor.execute("COMMIT")
        except Exception:
            cursor.execute("ROLLBACK")
            raise
        cursor.execute(f"SELECT COUNT(*) FROM {table} WHERE run_id LIKE %s", (f"{robot_id}-%",))
        counts[table] = cursor.fetchone()[0]
    return counts


def load_all(root: str, local_dir: str = "data/warehouse") -> dict[str, int]:
    robots = sorted({r.split("-")[0] for r in Store(root).run_ids()})
    totals = dict.fromkeys(TABLES, 0)
    with connect(local_dir) as connection:
        run_script(connection, "schema.sql")
        for robot in robots:
            build_tables(root, robot)
            for table, count in load_robot(connection, root, robot).items():
                totals[table] += count
        run_script(connection, "views.sql")
    return totals
