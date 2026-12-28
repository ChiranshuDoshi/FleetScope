"""Align the two telemetry streams and reduce them to window features."""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.signal import butter, sosfiltfilt

from . import quality
from .constants import (
    DT,
    HEAT_CAPACITY_J_PER_K,
    N_JOINTS,
    RATE_HZ,
    THERMAL_K_PER_W,
    WINDING_OHM,
)
from .storage import Store

WINDOW, HOP = 125, 62  # 250 ms windows, about 8 per second.
MIN_COVERAGE = 0.6
MOTOR_TOLERANCE = 0.18  # Resistance +/-8 % and thermal resistance +/-10 %, worst case.
FEATURES = ["track_rms_mrad", "current_hf_a", "missed_travel_mrad", "temp_residual_c"]
_BAND = butter(2, [8, 60], btype="bandpass", fs=RATE_HZ, output="sos")


@dataclass
class AlignedRun:
    run_id: str
    t: np.ndarray  # Seconds on the controller clock.
    command: dict[str, np.ndarray]
    state: dict[str, np.ndarray]  # Same grid as the command; gaps are interpolated.
    valid: np.ndarray  # False where the state was interpolated.
    issues: list[quality.Issue]
    skew_s: float
    metadata: dict


def load_run(store: Store, run_id: str, correct_skew: bool = True) -> AlignedRun:
    metadata = store.read_json("metadata", run_id)
    cmd_ns, command = store.read_stream("command", run_id)
    state_ns, state = store.read_stream("state", run_id)
    state, issues = quality.check_units(state, command, metadata["ambient_c"])
    issues += quality.check_timestamps(state_ns)

    t = (cmd_ns - cmd_ns[0]) * 1e-9
    t_state = (state_ns - cmd_ns[0]) * 1e-9
    skew = 0.0
    if correct_skew:
        skew, skew_issues = quality.check_clock(t_state, state["q_enc"], t, command["q_cmd"])
        issues += skew_issues
        t_state = t_state - skew

    # Snap each state sample to its command tick.
    tick = np.round(t_state / DT).astype(int)
    inside = (tick >= 0) & (tick < len(t))
    valid = np.zeros(len(t), dtype=bool)
    valid[tick[inside]] = True
    aligned = {}
    for name, values in state.items():
        grid = np.full((len(t), N_JOINTS), np.nan)
        grid[tick[inside]] = values[inside]
        for column in grid.T:
            column[~valid] = np.interp(t[~valid], t[valid], column[valid])
        aligned[name] = grid
    return AlignedRun(run_id, t, command, aligned, valid, issues, skew, metadata)


def missed_travel(q_enc: np.ndarray, q_cmd: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Commanded travel (rad) so far during the current run of identical readings.

    A slow joint repeats readings too, because the encoder has finite steps, but
    then the command has hardly moved either.
    """
    travel = np.zeros_like(q_enc)
    step = np.abs(np.diff(q_cmd, axis=0))
    frozen = (np.diff(q_enc, axis=0) == 0) & (valid[1:] & valid[:-1])[:, None]
    for i in range(1, len(q_enc)):
        travel[i] = np.where(frozen[i - 1], travel[i - 1] + step[i - 1], 0.0)
    return travel


def predicted_temperature(current: np.ndarray, start_c: np.ndarray, ambient_c: float) -> np.ndarray:
    """Winding temperature of a nominal motor that draws the measured current."""
    out = np.empty_like(current)
    temp = start_c.copy()
    for i, amps in enumerate(current):
        out[i] = temp
        cooling = (temp - ambient_c) / THERMAL_K_PER_W
        temp = temp + DT * (WINDING_OHM * amps**2 - cooling) / HEAT_CAPACITY_J_PER_K
    return out


def window_features(run: AlignedRun) -> pd.DataFrame:
    state, command = run.state, run.command
    error = state["q_enc"] - command["q_cmd"]
    current_hf = sosfiltfilt(_BAND, state["current_a"], axis=0)
    travel = missed_travel(state["q_enc"], command["q_cmd"], run.valid)
    start = state["temp_c"][:50].mean(axis=0)
    model = predicted_temperature(state["current_a"], start, run.metadata["ambient_c"])
    # Part of the residual can be a healthy motor that is off its datasheet, and that
    # part grows with the self-heating. Only the rest is evidence of a fault.
    self_heating = np.maximum(model - run.metadata["ambient_c"], 0.0)
    residual = state["temp_c"] - model - MOTOR_TOLERANCE * self_heating

    rows = []
    for begin in range(0, len(run.t) - WINDOW + 1, HOP):
        w = slice(begin, begin + WINDOW)
        if run.valid[w].mean() < MIN_COVERAGE:
            continue
        rows.append(
            {
                "t_s": np.full(N_JOINTS, run.t[begin] + WINDOW * DT / 2),
                "joint": np.arange(N_JOINTS),
                "track_rms_mrad": 1e3 * np.sqrt((error[w] ** 2).mean(axis=0)),
                "current_hf_a": np.sqrt((current_hf[w] ** 2).mean(axis=0)),
                "missed_travel_mrad": 1e3 * travel[w].max(axis=0),
                "temp_residual_c": residual[w].mean(axis=0),
            }
        )
    frame = pd.DataFrame({k: np.concatenate([r[k] for r in rows]) for k in rows[0]})
    frame.insert(0, "run_id", run.run_id)
    return frame
