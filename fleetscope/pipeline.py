"""Pipeline stages. The Airflow DAG and the CLI both call these functions.

Stages exchange files through the Store, so each can be retried alone, and
writing the same run twice gives the same files.
"""

import json
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

from .constants import N_JOINTS
from .diagnose import Params, detect
from .evaluate import evaluate, fit
from .features import AlignedRun, load_run, window_features
from .plan import RunPlan, load_config, plan_fleet
from .simulate import simulate
from .storage import COMMAND_COLUMNS, STATE_COLUMNS, Store, write_run


def _parallel(fn, items: list) -> list:
    workers = min(len(items), max((os.cpu_count() or 2) - 2, 1))
    if workers <= 1:
        return [fn(i) for i in items]
    with ProcessPoolExecutor(workers) as pool:
        return list(pool.map(fn, items, chunksize=max(len(items) // (workers * 4), 1)))


def runs_of(store: Store, robot_id: str | None = None) -> list[str]:
    return [r for r in store.run_ids() if robot_id is None or r.startswith(f"{robot_id}-")]


# --- Stage 1: robots produce raw telemetry ---------------------------------


def _simulate_one(job: tuple[str, RunPlan]) -> None:
    root, plan = job
    write_run(Store(root), plan, simulate(plan))


def simulate_fleet(root: str, config: Path | str | None = None, robot_id: str | None = None) -> int:
    plans = plan_fleet(load_config(config) if config else load_config())
    plans = [p for p in plans if robot_id is None or p.robot_id == robot_id]
    _parallel(_simulate_one, [(root, p) for p in plans])
    return len(plans)


# --- Stage 2: quality checks, alignment and window features ------------------


def aligned_frame(run: AlignedRun) -> pd.DataFrame:
    n = len(run.t)
    frame = {
        "run_id": np.repeat(run.run_id, n * N_JOINTS),
        "joint": np.tile(np.arange(N_JOINTS, dtype=np.int8), n),
        "t_s": np.repeat(np.round(run.t, 4), N_JOINTS),
    }
    for source, names in ((run.command, COMMAND_COLUMNS), (run.state, STATE_COLUMNS)):
        for name in names:
            frame[name] = source[name].reshape(-1).astype(np.float32)
    frame["is_valid"] = np.repeat(run.valid, N_JOINTS)
    return pd.DataFrame(frame)


def _process_one(job: tuple[str, str]) -> dict:
    root, run_id = job
    store = Store(root)
    run = load_run(store, run_id)
    store.write_parquet(
        store.path("processed", "telemetry", f"{run_id}.parquet"), aligned_frame(run)
    )
    features = window_features(run)
    store.write_parquet(store.path("processed", "windows", f"{run_id}.parquet"), features)
    issues = [asdict(i) for i in run.issues]
    store.write_json("processed/issues", run_id, {"issues": issues})
    return {"run_id": run_id, "issues": len(issues), "coverage": float(run.valid.mean())}


def process(root: str, robot_id: str | None = None) -> list[dict]:
    return _parallel(_process_one, [(root, r) for r in runs_of(Store(root), robot_id)])


# --- Stage 3: thresholds and diagnosis ---------------------------------------


def read_features(store: Store, split: str | None = None) -> dict[str, pd.DataFrame]:
    out = {}
    for run_id in store.run_ids():
        if split is None or store.read_json("metadata", run_id)["split"] == split:
            path = store.path("processed", "windows", f"{run_id}.parquet")
            out[run_id] = store.read_parquet(path)
    return out


def read_truth(store: Store, run_ids) -> dict[str, list[dict]]:
    return {r: store.read_json("ground_truth", r)["faults"] for r in run_ids}


def calibrate(root: str) -> Params:
    """Fit on the calibration split. Evaluation runs are never opened here."""
    store = Store(root)
    features = read_features(store, "calibration")
    params = fit(features, read_truth(store, features))
    store.write_json("models", "params", asdict(params))
    return params


def read_params(store: Store) -> Params:
    return Params(**store.read_json("models", "params"))


def diagnose(root: str) -> int:
    store = Store(root)
    params, total = read_params(store), 0
    for run_id, features in read_features(store).items():
        events = [asdict(e) for e in detect(features, params)]
        store.write_json("processed/events", run_id, {"events": events})
        total += len(events)
    return total


# --- Scoring ------------------------------------------------------------------


def score(root: str) -> dict:
    """Precision and recall on the evaluation split."""
    store = Store(root)
    features = read_features(store, "evaluation")
    summary, _ = evaluate(features, read_truth(store, features), read_params(store))
    summary["runs"] = len(features)
    store.write_json("reports", "evaluation", summary)
    return summary


def _uncorrected_one(job: tuple[str, str]) -> tuple[str, pd.DataFrame]:
    root, run_id = job
    return run_id, window_features(load_run(Store(root), run_id, correct_skew=False))


def skew_study(root: str) -> dict:
    """Detection on the evaluation split with and without the clock correction."""
    store = Store(root)
    after = read_features(store, "evaluation")
    truth, params = read_truth(store, after), read_params(store)
    before = dict(_parallel(_uncorrected_one, [(root, r) for r in after]))
    skewed = [r for r in after if store.read_json("ground_truth", r)["skew_ms"]]
    report = {"runs": len(after), "skewed_runs": len(skewed)}
    for name, features in (("uncorrected", before), ("corrected", after)):
        summary, pairs = evaluate(features, truth, params)
        false = [e.run_id for e, f in pairs if f is None]
        report[name] = {k: summary[k] for k in ("precision", "recall", "false_positives")}
        report[name]["false_positives_in_skewed_runs"] = sum(r in skewed for r in false)
    store.write_json("reports", "clock_skew", report)
    return report


def dump(payload: dict) -> str:
    return json.dumps(payload, indent=2)
