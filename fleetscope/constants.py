"""Names and nominal hardware values shared by the simulator and diagnostics."""

import numpy as np

RATE_HZ = 500
DT = 1.0 / RATE_HZ
N_JOINTS = 7
JOINTS = [
    "shoulder_pan",
    "shoulder_lift",
    "upper_arm_roll",
    "elbow_flex",
    "forearm_roll",
    "wrist_flex",
    "wrist_roll",
]

OVERHEAT = "motor_overheat"
DROPOUT = "encoder_dropout"
INSTABILITY = "controller_instability"
FAULT_MODES = [OVERHEAT, DROPOUT, INSTABILITY]  # Order matches fs_fault_kind in C++.

# Datasheet values. Individual robots deviate from these; diagnostics only know
# the nominal ones. Heat capacity is small on purpose so that a thermal fault
# plays out in seconds instead of tens of minutes.
KT_NM_PER_A = 0.1
WINDING_OHM = 0.1
THERMAL_K_PER_W = 3.0
HEAT_CAPACITY_J_PER_K = 5.0
ENCODER_STEP_RAD = 2 * np.pi / 2**16
