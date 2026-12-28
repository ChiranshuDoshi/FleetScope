"""Fetch the pretrained Pusher-v5 SAC actor and store its weights as .npz.

The checkpoint is a PyTorch zip, which embeds a pickle. It is pinned by commit
and SHA-256, and read with an unpickler that only allows tensor rebuilding, so
neither torch nor stable-baselines3 is needed and no pickled code can run.
"""

import collections
import hashlib
import io
import pickle
import sys
import zipfile
from pathlib import Path

import numpy as np
import requests

REVISION = "3e103602f3fba3500ee6f21d762c0ff3e94892ff"
URL = (
    "https://huggingface.co/farama-minari/Pusher-v5-SAC-expert/resolve/"
    f"{REVISION}/pusher-v5-SAC-expert/policy.pth"
)
SHA256 = "141e12467da97183c62426ea90e47cc5a8e6d63994014eaf10f814b65ac6fad1"
OUT = Path(__file__).resolve().parents[1] / "fleetscope" / "assets" / "policy.npz"
LAYERS = {"latent_pi.0": "l0", "latent_pi.2": "l1", "mu": "mu"}


def _rebuild(storage, offset, size, stride, *_):
    flat = storage[offset:]
    byte_strides = [s * flat.itemsize for s in stride]
    return np.lib.stride_tricks.as_strided(flat, size, byte_strides).copy()


class _TensorUnpickler(pickle.Unpickler):
    def __init__(self, archive: zipfile.ZipFile, root: str):
        super().__init__(io.BytesIO(archive.read(f"{root}/data.pkl")))
        self.archive, self.root = archive, root

    def find_class(self, module, name):
        if (module, name) == ("collections", "OrderedDict"):
            return collections.OrderedDict
        if (module, name) == ("torch._utils", "_rebuild_tensor_v2"):
            return _rebuild
        if (module, name) == ("torch", "FloatStorage"):
            return np.dtype("<f4")
        raise pickle.UnpicklingError(f"blocked global {module}.{name}")

    def persistent_load(self, pid):
        _, dtype, key, _, _ = pid
        return np.frombuffer(self.archive.read(f"{self.root}/data/{key}"), dtype=dtype)


def main() -> None:
    if OUT.exists():
        print(f"{OUT} already present")
        return
    response = requests.get(URL, timeout=60)
    response.raise_for_status()
    digest = hashlib.sha256(response.content).hexdigest()
    if digest != SHA256:
        sys.exit(f"checksum mismatch: expected {SHA256}, got {digest}")
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    root = next(n for n in archive.namelist() if n.endswith("/data.pkl")).rsplit("/", 1)[0]
    state = _TensorUnpickler(archive, root).load()
    weights = {}
    for source, target in LAYERS.items():
        weights[f"{target}_w"] = state[f"actor.{source}.weight"]
        weights[f"{target}_b"] = state[f"actor.{source}.bias"]
    np.savez(OUT, **weights)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
