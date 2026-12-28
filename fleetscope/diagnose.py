"""Turn window features into labelled failure events.

Two detectors look at the same features:

* Rules compare a feature with one fleet-wide threshold in physical units.
* The anomaly detector is a robust z-score against the healthy history of that
  joint, so it is stricter on quiet joints and more lenient on busy ones.

Either can raise an event. The label comes from the feature that triggered it.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .constants import DROPOUT, INSTABILITY, OVERHEAT
from .features import HOP, WINDOW

SIGNATURE = {
    DROPOUT: "missed_travel_mrad",
    INSTABILITY: "current_hf_a",
    OVERHEAT: "temp_residual_c",
}
# Consecutive windows needed. A dropout burst is short; the others persist.
PERSISTENCE = {DROPOUT: 1, INSTABILITY: 4, OVERHEAT: 6}
# Pause that still counts as one event. A frozen encoder only shows while its joint is
# commanded to move, and a joint can rest for a few seconds.
MERGE_GAP_S = {DROPOUT: 3.0, INSTABILITY: 1.0, OVERHEAT: 1.0}
HOP_S, WINDOW_S = HOP / 500, WINDOW / 500


@dataclass
class Params:
    rule: dict[str, float]  # Per mode, in the unit of its signature feature.
    anomaly_z: dict[str, float]  # Per mode.
    center: dict[str, list[float]]  # Per mode and joint, in log1p space.
    scale: dict[str, list[float]]

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=1) + "\n")

    @classmethod
    def load(cls, path: Path) -> "Params":
        return cls(**json.loads(path.read_text()))


@dataclass
class Event:
    run_id: str
    joint: int
    mode: str
    start_s: float
    end_s: float
    peak: float  # Largest sustained value of the signature feature.
    threshold: float
    detector: str  # "rule", "anomaly" or "rule+anomaly"
    confidence: float  # How far past its threshold the stronger detector was, 0.5 to 1.


def _matrix(features: pd.DataFrame, column: str) -> pd.DataFrame:
    return features.pivot(index="t_s", columns="joint", values=column)


def _sustained(values: np.ndarray, windows: int) -> np.ndarray:
    """Highest level held for `windows` rows in a row, spread over those rows."""
    if windows == 1:
        return values
    n = len(values)
    out = np.zeros_like(values)
    for i in range(n - windows + 1):
        level = values[i : i + windows].min(axis=0)
        out[i : i + windows] = np.maximum(out[i : i + windows], level)
    return out


def scores(features: pd.DataFrame, params: Params) -> dict[str, tuple]:
    """Per mode: (window times, sustained feature, sustained z), shaped (windows, joints)."""
    out = {}
    for mode, column in SIGNATURE.items():
        m = _matrix(features, column)
        raw = np.maximum(m.to_numpy(), 0.0)
        z = (np.log1p(raw) - params.center[mode]) / params.scale[mode]
        k = PERSISTENCE[mode]
        out[mode] = (m.index.to_numpy(), _sustained(raw, k), _sustained(z, k))
    return out


def fit_baseline(healthy: pd.DataFrame) -> Params:
    """Median and upper spread of every joint over healthy windows.

    The features are heavy-tailed: a joint is quiet for most of a run and busy for
    a moment. MAD only sees the quiet part and makes every busy moment look
    extreme, so the spread is taken from the 99th percentile instead.
    Thresholds start at infinity, which means no alarms.
    """
    center, scale = {}, {}
    for mode, column in SIGNATURE.items():
        logs = np.log1p(healthy[column].clip(lower=0))
        grouped = logs.groupby(healthy["joint"])
        median = grouped.median()
        spread = (grouped.quantile(0.99) - median) / 2.326  # Equals sigma for a normal.
        center[mode] = median.tolist()
        scale[mode] = spread.clip(lower=0.05).tolist()  # Floor for constant features.
    inf = {m: float("inf") for m in SIGNATURE}
    return Params(dict(inf), dict(inf), center, scale)


def detect(features: pd.DataFrame, params: Params) -> list[Event]:
    return detect_scored(features["run_id"].iloc[0], scores(features, params), params)


def detect_scored(run_id: str, scored: dict[str, tuple], params: Params) -> list[Event]:
    found = []
    for mode, (times, raw, z) in scored.items():
        by_rule, by_z = raw > params.rule[mode], z > params.anomaly_z[mode]
        for joint in range(raw.shape[1]):
            for lo, hi in _intervals(times, by_rule[:, joint] | by_z[:, joint], mode):
                rule = bool(by_rule[lo:hi, joint].any())
                anomaly = bool(by_z[lo:hi, joint].any())
                peak = raw[lo:hi, joint].max()
                margin = max(
                    peak / params.rule[mode], z[lo:hi, joint].max() / params.anomaly_z[mode]
                )
                found.append(
                    Event(
                        run_id=run_id,
                        joint=joint,
                        mode=mode,
                        start_s=float(times[lo] - WINDOW_S / 2),
                        end_s=float(times[hi - 1] + WINDOW_S / 2),
                        peak=float(peak),
                        threshold=float(params.rule[mode]),
                        detector="+".join(["rule"] * rule + ["anomaly"] * anomaly),
                        confidence=float(1 - 0.5 / max(margin, 1.0)),
                    )
                )
    return _root_causes(found)


def _intervals(times: np.ndarray, active: np.ndarray, mode: str) -> list[tuple[int, int]]:
    """Index ranges of active windows, joined across pauses shorter than the mode's MERGE_GAP_S."""
    hits = np.flatnonzero(active)
    if not len(hits):
        return []
    breaks = np.flatnonzero(np.diff(times[hits]) > MERGE_GAP_S[mode] + HOP_S)
    starts, ends = np.r_[hits[0], hits[breaks + 1]], np.r_[hits[breaks], hits[-1]] + 1
    return list(zip(starts, ends, strict=True))


def _overlap(a: Event, b: Event) -> bool:
    gap = max(MERGE_GAP_S[a.mode], MERGE_GAP_S[b.mode])
    return a.start_s <= b.end_s + gap and b.start_s <= a.end_s + gap


def _root_causes(events: list[Event]) -> list[Event]:
    """One event per incident.

    Joints are mechanically coupled, so a fault on one shakes its neighbours: of
    overlapping events with the same label only the strongest joint is kept. A
    frozen encoder also makes the servo jerk, so an instability that overlaps a
    dropout is taken as its consequence.
    """
    kept: list[Event] = []
    for mode in (DROPOUT, INSTABILITY, OVERHEAT):
        same = sorted((e for e in events if e.mode == mode), key=lambda e: -e.peak)
        chosen: list[Event] = []
        for e in same:
            explained = mode == INSTABILITY and any(
                k.mode == DROPOUT and _overlap(e, k) for k in kept
            )
            if not explained and not any(_overlap(e, c) for c in chosen):
                chosen.append(e)
        kept += chosen
    return sorted(kept, key=lambda e: e.start_s)
