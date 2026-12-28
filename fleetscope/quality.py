"""Data-quality checks on one run, and the repair for each problem that has one.

Only telemetry and run metadata are used here. The checks run before diagnosis
because each defect imitates a fault: a wrong unit looks like a broken sensor,
and a skewed clock looks like bad tracking.
"""

from dataclasses import dataclass

import numpy as np

from .constants import DT, KT_NM_PER_A

GAP_TICKS = 2.5
SKEW_ALARM_MS = 6.0
MAX_LAG_TICKS = 80  # Search range, +/-160 ms.
LAG_WINDOW_TICKS = 2000
MIN_MOTION_RAD = 0.02


@dataclass
class Issue:
    check: str  # "gap", "clock_skew", "unit_error" or "timestamp_order"
    column: str
    value: float  # Gap or skew in ms, unit scale factor, or row count.
    at_s: float
    action: str


def check_units(state: dict, command: dict, ambient_c: float) -> tuple[dict, list[Issue]]:
    """Recognise and convert the unit mix-ups that have a known scale factor."""
    fixed, issues = dict(state), []

    # Motors start near ambient, so the first second tells the scales apart.
    first = float(np.median(state["temp_c"][:500]))
    if abs((first - 32) / 1.8 - ambient_c) < abs(first - ambient_c):
        fixed["temp_c"] = (state["temp_c"] - 32) / 1.8
        issues.append(Issue("unit_error", "temp_c", 1.8, 0.0, "converted fahrenheit to celsius"))

    ratio = _amplitude_ratio(state["q_enc"], command["q_cmd"])
    if 25 < ratio < 120:
        fixed["q_enc"] = np.deg2rad(state["q_enc"])
        issue = Issue("unit_error", "q_enc", 180 / np.pi, 0.0, "converted degrees to radians")
        issues.append(issue)

    ratio = _amplitude_ratio(state["current_a"], command["tau_cmd"] / KT_NM_PER_A)
    if 200 < ratio < 5000:
        fixed["current_a"] = state["current_a"] / 1e3
        issues.append(Issue("unit_error", "current_a", 1e3, 0.0, "converted milliamps to amps"))
    return fixed, issues


def _amplitude_ratio(measured: np.ndarray, commanded: np.ndarray) -> float:
    return float(np.median(measured.std(axis=0) / np.maximum(commanded.std(axis=0), 1e-9)))


def check_timestamps(ts_ns: np.ndarray) -> list[Issue]:
    step = np.diff(ts_ns) * 1e-9
    at = (ts_ns - ts_ns[0]) * 1e-9
    issues = [
        Issue("gap", "ts_ns", float((step[i] - DT) * 1e3), float(at[i]), "windows masked")
        for i in np.flatnonzero(step > GAP_TICKS * DT)
    ]
    if backwards := int((step <= 0).sum()):
        issues.append(Issue("timestamp_order", "ts_ns", backwards, 0.0, "reported"))
    return issues


def estimate_skew_s(t_state, q_enc, t_cmd, q_cmd) -> float:
    """Clock offset of the state stream, found by sliding it against the command.

    Each joint in each 4 s window votes for the lag with the least squared
    difference. The median vote ignores a joint or a window that is faulty.
    Drift within a run is a few ms at most and is left in.
    """
    grid = np.column_stack([np.interp(t_cmd, t_state, q) for q in q_enc.T])
    lags = np.arange(-MAX_LAG_TICKS, MAX_LAG_TICKS + 1)
    votes = []
    for start in range(MAX_LAG_TICKS, len(t_cmd) - LAG_WINDOW_TICKS // 2, LAG_WINDOW_TICKS):
        stop = min(start + LAG_WINDOW_TICKS, len(t_cmd) - MAX_LAG_TICKS)
        reference = q_cmd[start:stop]
        moving = reference.std(axis=0) > MIN_MOTION_RAD
        if stop - start < LAG_WINDOW_TICKS // 4 or not moving.any():
            continue
        shifted = [grid[start + k : stop + k, moving] - reference[:, moving] for k in lags]
        cost = np.array([(d - d.mean(axis=0)).var(axis=0) for d in shifted])
        for j, best in enumerate(cost.argmin(axis=0)):
            if 0 < best < len(lags) - 1:
                a, b, c = cost[best - 1 : best + 2, j]
                curvature = a - 2 * b + c
                votes.append(lags[best] + (0.5 * (a - c) / curvature if curvature > 0 else 0.0))
    return float(np.median(votes)) * DT if votes else 0.0


def check_clock(t_state, q_enc, t_cmd, q_cmd) -> tuple[float, list[Issue]]:
    skew = estimate_skew_s(t_state, q_enc, t_cmd, q_cmd)
    if abs(skew) * 1e3 < SKEW_ALARM_MS:
        return 0.0, []
    return skew, [Issue("clock_skew", "ts_ns", skew * 1e3, 0.0, "timestamps shifted")]
