"""CLI, dashboard, DAG and LookML."""

import re
import runpy
from dataclasses import asdict, replace
from pathlib import Path

import lkml
import pytest
import yaml
from click.testing import CliRunner

from fleetscope import dashboard, warehouse
from fleetscope.cli import main
from fleetscope.constants import DROPOUT, INSTABILITY, OVERHEAT
from fleetscope.diagnose import fit_baseline
from fleetscope.features import load_run, window_features
from fleetscope.simulate import simulate
from fleetscope.storage import Store, write_run

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def skewed_store(tmp_path_factory, clean_plan):
    root = tmp_path_factory.mktemp("cli")
    store = Store(root)
    plan = replace(clean_plan, skew_ms=90.0)
    write_run(store, plan, simulate(plan))
    params = fit_baseline(window_features(load_run(store, plan.run_id)))
    params.rule = {OVERHEAT: 3.0, DROPOUT: 10.0, INSTABILITY: 20.0}
    store.write_json("models", "params", asdict(params))
    return root, plan.run_id


def test_plot_shows_the_false_alarm_only_on_the_raw_clock(skewed_store):
    root, run_id = skewed_store
    args = ["plot", run_id, "--data", str(root)]
    raw = CliRunner().invoke(main, [*args, "--raw-clock"])
    assert raw.exit_code == 0, raw.output
    assert Path(raw.output.strip()).stat().st_size > 10_000
    corrected = CliRunner().invoke(main, args)
    assert corrected.exit_code == 2 and "no failure found" in corrected.output
    chosen = CliRunner().invoke(main, [*args, "--joint", "2", "--at", "10"])
    assert chosen.exit_code == 0, chosen.output


def test_plot_rejects_unknown_run(skewed_store):
    result = CliRunner().invoke(main, ["plot", "R99-000", "--data", str(skewed_store[0])])
    assert result.exit_code == 2 and "no run R99-000" in result.output


@pytest.fixture(scope="module")
def view_columns(tmp_path_factory):
    with warehouse.connect(str(tmp_path_factory.mktemp("wh"))) as connection:
        warehouse.run_script(connection, "schema.sql")
        warehouse.run_script(connection, "views.sql")
        names = ["V_FAILURES", "V_FLEET_HEALTH", "V_DETECTION_QUALITY", "V_DATA_QUALITY"]
        yield {n: set(warehouse.query(connection, f"SELECT * FROM {n}").columns) for n in names}


def _lookml_views() -> dict[str, dict]:
    files = (ROOT / "lookml" / "views").glob("*.lkml")
    return {v["name"]: v for f in files for v in lkml.load(f.read_text())["views"]}


def test_lookml_reads_only_columns_that_exist(view_columns):
    for view in _lookml_views().values():
        table = view["sql_table_name"].split(".")[-1].strip()
        fields = view["dimensions"] + view.get("dimension_groups", []) + view["measures"]
        used = {c for f in fields for c in re.findall(r"\$\{TABLE\}\.(\w+)", f.get("sql", ""))}
        assert used and used <= view_columns[table], view["name"]


def test_dashboard_uses_only_defined_fields():
    defined = set()
    for name, view in _lookml_views().items():
        defined |= {f"{name}.{f['name']}" for f in view["dimensions"] + view["measures"]}
        for group in view.get("dimension_groups", []):
            defined |= {f"{name}.{group['name']}_{t}" for t in group["timeframes"]}
    (spec,) = yaml.safe_load((ROOT / "lookml" / "fleet_health.dashboard.lookml").read_text())
    for element in spec["elements"]:
        assert set(element["fields"]) <= defined, element["name"]


def test_dag_loads_with_expected_order():
    pytest.importorskip("airflow")
    path = ROOT / "dags" / "fleetscope_pipeline.py"
    dag = runpy.run_path(str(path))["dag_object"]
    assert dag.dag_id == "fleetscope_pipeline"
    downstream = {t.task_id: t.downstream_task_ids for t in dag.tasks}
    assert downstream["list_robots"] == {"collect_telemetry"}
    assert downstream["collect_telemetry"] == {"check_and_align"}
    assert downstream["load_snowflake"] == {"open_jira_tickets", "score"}


def test_dashboard_escapes_text():
    import pandas as pd

    html = dashboard._table(pd.DataFrame({"a": ["<script>"]}), set())
    assert "<script>" not in html
