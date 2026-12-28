#!/usr/bin/env bash
# Run the whole DAG once in a throwaway local Airflow, without a scheduler.
set -euo pipefail
cd "$(dirname "$0")/.."
export AIRFLOW_HOME="$PWD/airflow_home"
export AIRFLOW__CORE__DAGS_FOLDER="$PWD/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export FLEETSCOPE_DATA="${FLEETSCOPE_DATA:-$PWD/data/airflow}"
export PYTHONPATH="$PWD"
export PATH="$PWD/.venv/bin:$PATH"
airflow db migrate >/dev/null
exec airflow dags test fleetscope_pipeline "${1:-2026-03-16}"
