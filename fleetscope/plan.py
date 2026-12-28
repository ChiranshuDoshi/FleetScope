"""Decide, from one seed, what happens in every run of the fleet."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import yaml

from .constants import DROPOUT, FAULT_MODES, INSTABILITY, N_JOINTS, OVERHEAT

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "fleet.yaml"


@dataclass
class Fault:
    mode: str
    joint: int
    start_s: float
    end_s: float
    severity: float


@dataclass
class RunPlan:
    run_id: str
    robot_id: str
    split: str  # "calibration" or "evaluation"
    started_at: str
    duration_s: float
    seed: int
    ambient_c: float
    payload_kg: float
    bumps: list[tuple[float, int, float]]  # (time, joint, torque)
    faults: list[Fault]
    # Logging defects. These are ground truth and never reach the pipeline.
    gaps_ms: list[tuple[float, float]] = field(default_factory=list)  # (start_s, length_ms)
    skew_ms: float = 0.0
    drift_ppm: float = 0.0
    unit_error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def load_config(path: Path | str = DEFAULT_CONFIG) -> dict:
    return yaml.safe_load(Path(path).read_text())


def plan_fleet(cfg: dict) -> list[RunPlan]:
    start = datetime.fromisoformat(cfg["start"])
    spacing = timedelta(days=cfg["days"]) / cfg["runs_per_robot"]
    plans = []
    for r in range(cfg["robots"]):
        for k in range(cfg["runs_per_robot"]):
            seed = [cfg["seed"], r, k]
            begin = start + k * spacing + timedelta(minutes=7 * r)
            split = "calibration" if k < cfg["calibration_runs_per_robot"] else "evaluation"
            plans.append(_plan_run(cfg, f"R{r + 1:02d}", k, split, begin, seed))
    return plans


def _plan_run(cfg, robot_id, k, split, begin, seed) -> RunPlan:
    rng = np.random.default_rng(seed)
    f, n, log = cfg["faults"], cfg["nuisance"], cfg["logging"]
    length = cfg["run_seconds"]

    faults = []
    if rng.random() < f["p_faulty"]:
        count = 2 if rng.random() < f["p_second"] else 1
        for mode in rng.choice(FAULT_MODES, size=count, replace=False):
            t0 = rng.uniform(0.2, 0.45 if mode == OVERHEAT else 0.7) * length
            t1 = min(t0 + rng.uniform(*f["duration_s"][str(mode)]), length)
            severity = rng.uniform(*f["severity"])
            faults.append(Fault(str(mode), int(rng.integers(N_JOINTS)), t0, t1, severity))

    bumps = []
    if rng.random() < n["p_bump"]:
        for _ in range(rng.integers(1, 4)):
            torque = rng.uniform(*n["bump_nm"]) * rng.choice([-1, 1])
            bumps.append((rng.uniform(1, length - 1), int(rng.integers(N_JOINTS)), float(torque)))

    gaps = []
    if rng.random() < log["p_gap"]:
        for _ in range(rng.integers(1, 4)):
            gaps.append((rng.uniform(1, length - 1), rng.uniform(*log["gap_ms"])))
    skew = drift = 0.0
    if rng.random() < log["p_clock_skew"]:
        skew = rng.uniform(*log["skew_ms"]) * rng.choice([-1, 1])
        drift = rng.uniform(-1, 1) * log["drift_ppm"]
    units = ["temp_fahrenheit", "position_degrees", "current_milliamps"]
    unit_error = str(rng.choice(units)) if rng.random() < log["p_unit_error"] else None

    return RunPlan(
        run_id=f"{robot_id}-{k:03d}",
        robot_id=robot_id,
        split=split,
        started_at=begin.isoformat(),
        duration_s=length,
        seed=int(rng.integers(2**31)),
        ambient_c=float(rng.uniform(*n["ambient_c"])),
        payload_kg=float(rng.uniform(*n["payload_kg"])) if rng.random() < n["p_payload"] else 0.0,
        bumps=bumps,
        faults=faults,
        gaps_ms=gaps,
        skew_ms=float(skew),
        drift_ppm=float(drift),
        unit_error=unit_error,
    )


__all__ = ["DROPOUT", "INSTABILITY", "OVERHEAT", "Fault", "RunPlan", "load_config", "plan_fleet"]
