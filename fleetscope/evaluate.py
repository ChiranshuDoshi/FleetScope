"""Score events against the injected faults, and fit thresholds.

An event is a true positive if an unmatched injected fault of the same mode in
the same run overlaps it in time. Matching is one to one, so a second event for
the same fault counts as a false positive. Whether the joint is also right is
reported separately.
"""

import numpy as np
import pandas as pd

from .constants import FAULT_MODES
from .diagnose import Event, Params, detect_scored, fit_baseline, scores

TOLERANCE_S = 0.5


def match(events: list[Event], faults: list[dict]) -> list[tuple[Event | None, dict | None]]:
    """Pairs events with faults of one run. None marks a miss or a false alarm."""
    free, pairs = list(faults), []
    for e in sorted(events, key=lambda e: -e.confidence):
        hits = [
            f
            for f in free
            if f["mode"] == e.mode
            and e.start_s <= f["end_s"] + TOLERANCE_S
            and f["start_s"] <= e.end_s + TOLERANCE_S
        ]
        best = min(hits, key=lambda f: abs(f["start_s"] - e.start_s), default=None)
        if best is not None:
            free.remove(best)
        pairs.append((e, best))
    return pairs + [(None, f) for f in free]


def summarise(pairs: list[tuple]) -> dict:
    def stats(rows):
        tp = sum(e is not None and f is not None for e, f in rows)
        fp = sum(f is None for _, f in rows)
        fn = sum(e is None for e, _ in rows)
        precision = tp / (tp + fp) if tp + fp else 1.0
        recall = tp / (tp + fn) if tp + fn else 1.0
        return {
            "true_positives": tp,
            "false_positives": fp,
            "false_negatives": fn,
            "precision": round(precision, 4),
            "recall": round(recall, 4),
        }

    result = stats(pairs)
    matched = [(e, f) for e, f in pairs if e and f]
    right_joint = sum(e.joint == f["joint"] for e, f in matched)
    result["joint_accuracy"] = round(right_joint / len(matched), 4) if matched else None
    result["by_mode"] = {
        m: stats([(e, f) for e, f in pairs if (e.mode if e else f["mode"]) == m])
        for m in FAULT_MODES
    }
    return result


def evaluate(features: dict[str, pd.DataFrame], truth: dict[str, list[dict]], params: Params):
    return _evaluate({r: scores(f, params) for r, f in features.items()}, truth, params)


def _evaluate(scored: dict[str, dict], truth: dict[str, list[dict]], params: Params):
    pairs = []
    for run_id, s in scored.items():
        pairs += match(detect_scored(run_id, s, params), truth[run_id])
    return summarise(pairs), pairs


def _f1(summary: dict) -> float:
    tp = summary["true_positives"]
    return 2 * tp / max(2 * tp + summary["false_positives"] + summary["false_negatives"], 1)


def fit(features: dict[str, pd.DataFrame], truth: dict[str, list[dict]]) -> Params:
    """Fit on calibration runs only.

    The baseline comes from the runs without a fault. Then each mode gets the rule
    threshold with the best F1, and the z threshold that adds most on top of it.
    """
    params = fit_baseline(pd.concat([f for r, f in features.items() if not truth[r]]))
    scored = {r: scores(f, params) for r, f in features.items()}
    for mode in FAULT_MODES:  # Overheat, then dropout, then instability, which depends on it.
        for index, target in [(1, params.rule), (2, params.anomaly_z)]:
            levels = np.sort([p[mode][index].max() for p in scored.values()])
            candidates = (levels[1:] + levels[:-1]) / 2
            best = (-1.0, float("inf"))
            for candidate in candidates[candidates > 0]:
                target[mode] = float(candidate)
                summary, _ = _evaluate(scored, truth, params)
                # Ties go to the higher threshold, which raises fewer alarms.
                best = max(best, (_f1(summary), float(candidate)))
            target[mode] = best[1]
    return params
