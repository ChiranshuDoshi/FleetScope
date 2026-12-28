"""ctypes binding for the C++ fault injectors (cpp/include/fleetscope/c_api.h)."""

import ctypes as C
import os
import sys
from pathlib import Path

import numpy as np

_DOUBLES = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")


class _Fault(C.Structure):
    _fields_ = [
        ("kind", C.c_int32),
        ("joint", C.c_int32),
        ("start_s", C.c_double),
        ("end_s", C.c_double),
        ("severity", C.c_double),
    ]


def library_path() -> Path:
    if override := os.environ.get("FLEETSCOPE_INJECTORS"):
        return Path(override)
    ext = "dylib" if sys.platform == "darwin" else "so"
    return Path(__file__).parent / "_native" / f"libfleetscope_injectors.{ext}"


def _load() -> C.CDLL:
    path = library_path()
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing; run `make native` to build the injectors")
    lib = C.CDLL(str(path))
    lib.fs_rig_create.restype = C.c_void_p
    lib.fs_rig_create.argtypes = [C.c_int32, _DOUBLES, _DOUBLES, _DOUBLES, C.c_double, _DOUBLES]
    lib.fs_rig_create.argtypes += [C.POINTER(_Fault), C.c_int32, C.c_uint64]
    lib.fs_rig_destroy.argtypes = [C.c_void_p]
    lib.fs_rig_destroy.restype = None
    lib.fs_last_error.restype = C.c_char_p
    lib.fs_rig_encoder.argtypes = [C.c_void_p, C.c_double, C.c_double, C.c_void_p, C.c_void_p]
    lib.fs_rig_encoder.restype = None
    lib.fs_rig_feedback.argtypes = [C.c_void_p, C.c_double, C.c_void_p, C.c_void_p]
    lib.fs_rig_feedback.restype = None
    lib.fs_rig_thermal.argtypes = [C.c_void_p, C.c_double, C.c_double, C.c_void_p, C.c_void_p]
    lib.fs_rig_thermal.restype = None
    return lib


class InjectorRig:
    """One arm's injectors. Faults are (kind, joint, start_s, end_s, severity)."""

    def __init__(
        self, resistance, thermal_resistance, heat_capacity, ambient_c, temp0, faults, seed
    ):
        self._lib = _load()
        arrays = [
            np.ascontiguousarray(a, dtype=np.float64)
            for a in (resistance, thermal_resistance, heat_capacity, temp0)
        ]
        n = len(arrays[0])
        table = (_Fault * max(len(faults), 1))(*[_Fault(*f) for f in faults])
        self._rig = self._lib.fs_rig_create(
            n, *arrays[:3], ambient_c, arrays[3], table, len(faults), seed
        )
        if not self._rig:
            raise ValueError(self._lib.fs_last_error().decode())

    # The pointer variants skip per-call array checks; callers own the buffers.
    def encoder(self, t, dt, src, dst):
        self._lib.fs_rig_encoder(self._rig, t, dt, src, dst)

    def feedback(self, t, src, dst):
        self._lib.fs_rig_feedback(self._rig, t, src, dst)

    def thermal(self, t, dt, current, temp):
        self._lib.fs_rig_thermal(self._rig, t, dt, current, temp)

    def close(self):
        if self._rig:
            self._lib.fs_rig_destroy(self._rig)
            self._rig = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
