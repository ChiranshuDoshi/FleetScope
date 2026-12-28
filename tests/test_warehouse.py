import copy
import json

import pytest
import yaml

from fleetscope import pipeline, tickets, warehouse
from fleetscope.plan import load_config


@pytest.fixture(scope="module")
def loaded(tmp_path_factory):
    """Two robots through every stage, with the emulated warehouse left open."""
    root = tmp_path_factory.mktemp("fleet")
    cfg = copy.deepcopy(load_config())
    cfg |= {"robots": 2, "runs_per_robot": 10, "calibration_runs_per_robot": 5}
    (root / "fleet.yaml").write_text(yaml.safe_dump(cfg))
    data = str(root / "data")
    assert pipeline.simulate_fleet(data, root / "fleet.yaml") == 20
    pipeline.process(data)
    pipeline.calibrate(data)
    pipeline.diagnose(data)
    summary = pipeline.score(data)
    totals = warehouse.load_all(data, str(root / "wh"))
    with warehouse.connect(str(root / "wh")) as connection:
        yield data, str(root / "wh"), connection, totals, summary


def count(connection, table):
    return int(warehouse.query(connection, f"SELECT COUNT(*) AS n FROM {table}").n[0])


def test_every_sample_arrives(loaded):
    _, _, connection, totals, _ = loaded
    assert totals["RUNS"] == 20
    assert totals["TELEMETRY"] == 20 * 10_000 * 7
    nulls = "SELECT COUNT(*) AS n FROM TELEMETRY WHERE q_enc IS NULL OR temp_c IS NULL"
    assert warehouse.query(connection, nulls).n[0] == 0


def test_reload_replaces_instead_of_appending(loaded):
    data, _, connection, totals, _ = loaded
    again = warehouse.load_robot(connection, data, "R01")
    assert again["TELEMETRY"] == 10 * 10_000 * 7
    for table in warehouse.TABLES:
        assert count(connection, table) == totals[table]


def test_sql_scores_match_python_scores(loaded):
    _, _, connection, _, summary = loaded
    rows = warehouse.query(connection, "SELECT * FROM V_DETECTION_QUALITY")
    for row in rows.itertuples():
        expected = summary["by_mode"][row.mode]
        assert int(row.detected) == expected["true_positives"]
        assert int(row.alarms) - int(row.correct_alarms) == expected["false_positives"]


def test_each_failure_gets_exactly_one_ticket(loaded):
    data, _, connection, _, _ = loaded
    where = "V_FAILURES WHERE split = 'evaluation'"
    expected = count(connection, where)
    assert expected > 0
    assert tickets.open_tickets(connection, data) == expected
    assert tickets.open_tickets(connection, data) == 0
    # A crash before the record is written makes the pipeline send again.
    connection.cursor().execute("DELETE FROM JIRA_TICKETS")
    assert tickets.open_tickets(connection, data) == expected
    with open(f"{data}/jira_outbox.jsonl") as f:
        issues = [json.loads(line) for line in f]
    assert len(issues) == len({i["failure_id"] for i in issues}) == expected
