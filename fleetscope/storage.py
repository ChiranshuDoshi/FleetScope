"""Telemetry files. The root can be a local path or gs://bucket/prefix (via fsspec).

telemetry/stream=command/robot_id=R01/R01-000.parquet   controller clock
telemetry/stream=state/robot_id=R01/R01-000.parquet     joint driver clock
metadata/R01-000.json                                   what an operator would know
ground_truth/R01-000.json                               injected faults, scoring only
"""

import json

import fsspec
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .constants import DT, N_JOINTS
from .plan import RunPlan

COMMAND_COLUMNS = ["q_cmd", "qd_cmd", "tau_cmd"]
STATE_COLUMNS = ["q_enc", "current_a", "torque_nm", "temp_c"]


class Store:
    def __init__(self, root: str):
        self.fs, self.root = fsspec.core.url_to_fs(str(root))

    def path(self, *parts: str) -> str:
        return "/".join([self.root.rstrip("/"), *parts])

    def telemetry_path(self, stream: str, run_id: str) -> str:
        robot = run_id.split("-")[0]
        return self.path("telemetry", f"stream={stream}", f"robot_id={robot}", f"{run_id}.parquet")

    def _open(self, path: str, mode: str):
        if "w" in mode:
            self.fs.makedirs(path.rsplit("/", 1)[0], exist_ok=True)
        return self.fs.open(path, mode)

    def write_json(self, kind: str, run_id: str, payload: dict) -> None:
        with self._open(self.path(kind, f"{run_id}.json"), "w") as f:
            json.dump(payload, f, indent=1)

    def read_json(self, kind: str, run_id: str) -> dict:
        with self._open(self.path(kind, f"{run_id}.json"), "r") as f:
            return json.load(f)

    def run_ids(self) -> list[str]:
        files = self.fs.glob(self.path("metadata", "*.json"))
        return sorted(f.rsplit("/", 1)[1].removesuffix(".json") for f in files)

    def write_parquet(self, path: str, frame: pd.DataFrame) -> None:
        table = pa.Table.from_pandas(frame, preserve_index=False)
        with self._open(path, "wb") as f:
            pq.write_table(table, f, compression="zstd")

    def read_parquet(self, path: str) -> pd.DataFrame:
        with self._open(path, "rb") as f:
            return pq.read_table(f).to_pandas()

    def read_stream(self, stream: str, run_id: str) -> tuple[np.ndarray, dict[str, np.ndarray]]:
        """Returns (timestamps_ns, {column: (ticks, 7) array})."""
        frame = self.read_parquet(self.telemetry_path(stream, run_id))
        columns = COMMAND_COLUMNS if stream == "command" else STATE_COLUMNS
        ts = frame["ts_ns"].to_numpy()[::N_JOINTS]
        return ts, {c: frame[c].to_numpy(np.float64).reshape(-1, N_JOINTS) for c in columns}


def _long(ts: np.ndarray, columns: dict[str, np.ndarray]) -> pd.DataFrame:
    frame = {"ts_ns": np.repeat(ts, N_JOINTS)}
    frame["joint"] = np.tile(np.arange(N_JOINTS, dtype=np.int8), len(ts))
    for name, values in columns.items():
        frame[name] = values.reshape(-1).astype(np.float32)
    return pd.DataFrame(frame)


def write_run(store: Store, plan: RunPlan, log: dict[str, np.ndarray]) -> None:
    """Apply the planned logging defects and write the run."""
    rng = np.random.default_rng([plan.seed, 1])
    n = len(log["q_cmd"])
    t = np.arange(n) * DT
    epoch_ns = pd.Timestamp(plan.started_at).value
    command_ts = epoch_ns + np.round(t * 1e9).astype(np.int64)

    # The joint driver stamps its own data. A wrong clock shifts and stretches it.
    driver_t = t + plan.skew_ms * 1e-3 + plan.drift_ppm * 1e-6 * t + rng.normal(0, 20e-6, n)
    state_ts = epoch_ns + np.round(driver_t * 1e9).astype(np.int64)

    state = {c: log[c].copy() for c in STATE_COLUMNS}
    if plan.unit_error == "temp_fahrenheit":
        state["temp_c"] = state["temp_c"] * 9 / 5 + 32
    elif plan.unit_error == "position_degrees":
        state["q_enc"] = np.rad2deg(state["q_enc"])
    elif plan.unit_error == "current_milliamps":
        state["current_a"] = state["current_a"] * 1e3

    keep = np.ones(n, dtype=bool)
    for start_s, length_ms in plan.gaps_ms:
        keep[(t >= start_s) & (t < start_s + length_ms * 1e-3)] = False
    state = {c: v[keep] for c, v in state.items()}

    command = _long(command_ts, {c: log[c] for c in COMMAND_COLUMNS})
    store.write_parquet(store.telemetry_path("command", plan.run_id), command)
    store.write_parquet(store.telemetry_path("state", plan.run_id), _long(state_ts[keep], state))

    metadata = {
        "run_id": plan.run_id,
        "robot_id": plan.robot_id,
        "split": plan.split,
        "started_at": plan.started_at,
        "duration_s": plan.duration_s,
        "ambient_c": round(plan.ambient_c + float(rng.normal(0, 0.5)), 1),
        "policy": "farama-minari/Pusher-v5-SAC-expert",
    }
    truth = plan.to_dict()
    store.write_json("ground_truth", plan.run_id, truth)
    store.write_json("metadata", plan.run_id, metadata)  # Last: marks the run as complete.
