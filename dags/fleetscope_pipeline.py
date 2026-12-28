"""Daily FleetScope run: one mapped task per robot, then fleet-wide steps.

Tasks pass only the store root and small summaries through XCom. The telemetry
stays in Parquet (gs:// on Cloud Composer, a folder locally).
"""

import os
from datetime import datetime, timedelta

from airflow.sdk import dag, task

ROOT = os.environ.get("FLEETSCOPE_DATA", "data")
CONFIG = os.environ.get("FLEETSCOPE_CONFIG") or None
LOCAL_WAREHOUSE = os.environ.get("FLEETSCOPE_LOCAL_WAREHOUSE", f"{ROOT}/warehouse")
MIN_COVERAGE = 0.9


@dag(
    dag_id="fleetscope_pipeline",
    schedule="@daily",
    start_date=datetime(2026, 3, 1),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=2)},
    tags=["fleetscope"],
)
def fleetscope_pipeline():
    @task
    def list_robots() -> list[str]:
        from fleetscope.plan import load_config

        cfg = load_config(CONFIG) if CONFIG else load_config()
        return [f"R{i + 1:02d}" for i in range(cfg["robots"])]

    @task
    def collect_telemetry(robot_id: str) -> str:
        """The simulator stands in for the robots uploading their logs."""
        from fleetscope.pipeline import simulate_fleet

        simulate_fleet(ROOT, CONFIG, robot_id)
        return robot_id

    @task
    def check_and_align(robot_id: str) -> dict:
        from fleetscope.pipeline import process

        runs = process(ROOT, robot_id)
        worst = min(runs, key=lambda r: r["coverage"])
        if worst["coverage"] < MIN_COVERAGE:
            raise ValueError(f"{worst['run_id']} has only {worst['coverage']:.0%} of its samples")
        return {"robot_id": robot_id, "issues": sum(r["issues"] for r in runs)}

    @task
    def calibrate(checks: list[dict]) -> dict:
        from fleetscope.pipeline import calibrate

        print(f"data-quality issues: {sum(c['issues'] for c in checks)}")
        return calibrate(ROOT).rule

    @task
    def diagnose(_thresholds: dict) -> int:
        from fleetscope.pipeline import diagnose

        return diagnose(ROOT)

    @task
    def load_snowflake(_failures: int) -> dict:
        from fleetscope.warehouse import load_all

        return load_all(ROOT, LOCAL_WAREHOUSE)

    @task
    def open_jira_tickets(_loaded: dict) -> int:
        from fleetscope import tickets, warehouse

        with warehouse.connect(LOCAL_WAREHOUSE) as connection:
            return tickets.open_tickets(connection, ROOT)

    @task
    def score(_loaded: dict) -> dict:
        from fleetscope.pipeline import score

        return score(ROOT)

    robots = collect_telemetry.expand(robot_id=list_robots())
    checks = check_and_align.expand(robot_id=robots)
    loaded = load_snowflake(diagnose(calibrate(checks)))
    open_jira_tickets(loaded)
    score(loaded)


dag_object = fleetscope_pipeline()
