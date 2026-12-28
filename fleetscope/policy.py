"""Numpy inference for the pretrained SAC actor (Pusher-v5, 23 obs -> 7 torques)."""

from pathlib import Path

import numpy as np

WEIGHTS = Path(__file__).parent / "assets" / "policy.npz"
ACTION_LIMIT_NM = 2.0


class PusherPolicy:
    def __init__(self, path: Path = WEIGHTS):
        if not path.exists():
            raise FileNotFoundError(f"{path} is missing; run `make policy` to fetch the weights")
        with np.load(path) as w:
            self._w = {k: w[k].astype(np.float64) for k in w.files}

    def __call__(self, obs: np.ndarray) -> np.ndarray:
        """Deterministic action: the tanh-squashed mean, scaled to the torque limits."""
        w = self._w
        h = np.maximum(w["l0_w"] @ obs + w["l0_b"], 0.0)
        h = np.maximum(w["l1_w"] @ h + w["l1_b"], 0.0)
        return ACTION_LIMIT_NM * np.tanh(w["mu_w"] @ h + w["mu_b"])
