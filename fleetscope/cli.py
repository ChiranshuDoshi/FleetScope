"""Command line for running the pipeline and investigating failures."""

import json
import time
from pathlib import Path

import click

from . import pipeline
from .constants import FAULT_MODES, JOINTS, N_JOINTS
from .storage import Store

data_option = click.option("--data", default="data", show_default=True, help="Store root.")


@click.group()
def main():
    """FleetScope: find out what failed, when, and why."""


@main.command("run-all")
@data_option
@click.option("--config", type=click.Path(exists=True), help="Defaults to config/fleet.yaml.")
def run_all(data, config):
    """Run every stage, from simulation to dashboard."""
    from . import dashboard, tickets, warehouse

    local = f"{data}/warehouse"

    def ticket_stage():
        with warehouse.connect(local) as connection:
            return f"{tickets.open_tickets(connection, data)} opened"

    def dashboard_stage():
        with warehouse.connect(local) as connection:
            return dashboard.write(connection, Path(data) / "dashboard.html")

    stages = [
        ("simulate", lambda: f"{pipeline.simulate_fleet(data, config)} runs"),
        ("process", lambda: f"{len(pipeline.process(data))} runs"),
        ("calibrate", lambda: pipeline.calibrate(data).rule),
        ("diagnose", lambda: f"{pipeline.diagnose(data)} failures"),
        ("load warehouse", lambda: warehouse.load_all(data, local)),
        ("tickets", ticket_stage),
        ("dashboard", dashboard_stage),
        ("score", lambda: pipeline.dump(pipeline.score(data))),
    ]
    for name, stage in stages:
        begin = time.monotonic()
        result = stage()
        click.echo(f"[{time.monotonic() - begin:5.1f} s] {name}: {result}")


@main.command()
@data_option
@click.option("--mode", type=click.Choice(FAULT_MODES))
@click.option("--robot", help="For example R03.")
@click.option("--limit", default=30, show_default=True)
def failures(data, mode, robot, limit):
    """List diagnosed failures."""
    store, shown = Store(data), 0
    click.echo(f"{'run':9} {'joint':17} {'mode':24} {'start':>6} {'end':>6} {'conf':>5}  detector")
    for run_id in pipeline.runs_of(store, robot):
        for e in store.read_json("processed/events", run_id)["events"]:
            if (mode is None or e["mode"] == mode) and shown < limit:
                shown += 1
                joint = f"{e['joint']} {JOINTS[e['joint']]}"
                span = f"{e['start_s']:6.2f} {e['end_s']:6.2f} {e['confidence']:5.2f}"
                click.echo(f"{run_id:9} {joint:17} {e['mode']:24} {span}  {e['detector']}")


@main.command()
@click.argument("run_id")
@data_option
@click.option("--joint", type=click.IntRange(0, N_JOINTS - 1), help="Default: the first failure's.")
@click.option("--at", type=float, help="Centre of the plot in seconds. Default: the failure.")
@click.option("--span", default=4.0, show_default=True, help="Seconds before and after.")
@click.option("--raw-clock", is_flag=True, help="Do not correct clock skew.")
@click.option("--out", type=click.Path(path_type=Path), help="PNG path.")
def plot(run_id, data, joint, at, span, raw_clock, out):
    """Plot measured against commanded telemetry around a failure in RUN_ID.

    With --raw-clock the run is diagnosed again without the clock correction, to
    show what the pipeline would have reported.
    """
    from .diagnose import detect
    from .features import load_run, window_features
    from .plot import plot_run

    store = Store(data)
    if run_id not in store.run_ids():
        raise click.BadParameter(f"no run {run_id} in {data}", param_hint="RUN_ID")
    run = load_run(store, run_id, correct_skew=not raw_clock)
    events = [vars(e) for e in detect(window_features(run), pipeline.read_params(store))]
    candidates = [e for e in events if joint is None or e["joint"] == joint]
    if candidates:
        joint = candidates[0]["joint"]
        at = candidates[0]["start_s"] if at is None else at
    elif joint is None or at is None:
        raise click.UsageError("no failure found in this run; pass --joint and --at")
    note = "clock skew not corrected" if raw_clock else ""
    if run.skew_s:
        note = f"clock skew of {run.skew_s * 1e3:.0f} ms corrected"
    suffix = "-raw-clock" if raw_clock else ""
    out = out or Path(data) / "plots" / f"{run_id}-j{joint}{suffix}.png"
    start, end = max(at - span, 0.0), min(at + span, float(run.t[-1]))
    click.echo(plot_run(run, joint, start, end, events, out, note))


@main.command()
@data_option
def score(data):
    """Precision and recall on the evaluation runs."""
    click.echo(pipeline.dump(pipeline.score(data)))


@main.command("clock-skew")
@data_option
def clock_skew(data):
    """Compare false alarms with and without the clock correction."""
    click.echo(pipeline.dump(pipeline.skew_study(data)))


@main.command()
@data_option
@click.argument("sql")
def sql(data, sql):
    """Run a query against the warehouse."""
    from . import warehouse

    with warehouse.connect(f"{data}/warehouse") as connection:
        click.echo(warehouse.query(connection, sql).to_string(index=False))


@main.command("tickets")
@data_option
def list_tickets(data):
    """Show the tickets that the local Jira stand-in received."""
    path = Path(data) / "jira_outbox.jsonl"
    for line in path.read_text().splitlines() if path.exists() else []:
        issue = json.loads(line)
        click.echo(f"{issue['key']:10} {issue['priority']:7} {issue['summary']}")


if __name__ == "__main__":
    main()
