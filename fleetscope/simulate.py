"""Run one arm in MuJoCo at 500 Hz and log what a real robot would log.

Two copies of the arm are simulated. The *planner* is a clean model that the
pretrained RL policy drives at 20 Hz; its joint trajectory is the command. The
*plant* is the robot: slightly different parameters, payload, bumps, and a PD
servo with torque feed-forward that tracks the command. The C++ injectors act
inside the plant's servo loop, so a fault changes the motion and not just the log.
"""

from pathlib import Path

import mujoco
import numpy as np

from .constants import (
    DT,
    ENCODER_STEP_RAD,
    FAULT_MODES,
    HEAT_CAPACITY_J_PER_K,
    KT_NM_PER_A,
    N_JOINTS,
    THERMAL_K_PER_W,
    WINDING_OHM,
)
from .native import InjectorRig
from .plan import RunPlan
from .policy import PusherPolicy

MODEL_XML = Path(__file__).parent / "assets" / "pusher_v5.xml"
POLICY_TICKS = 25  # 20 Hz, the rate the policy was trained at.
EPISODE_TICKS = 100 * POLICY_TICKS  # The training horizon, 5 s.
HOMING_TICKS = 500
CYCLE_TICKS = EPISODE_TICKS + HOMING_TICKS
SERVO_BANDWIDTH = 25.0  # rad/s
TORQUE_LIMIT_NM = 8.0
DERATE_START_C, DERATE_END_C = 90.0, 130.0
VELOCITY_FILTER = 0.25
J = slice(0, N_JOINTS)


def _model(payload_kg=0.0, damping_scale=1.0) -> mujoco.MjModel:
    spec = mujoco.MjSpec.from_file(str(MODEL_XML))
    spec.option.timestep = DT
    for a in spec.actuators:
        a.ctrlrange = [-TORQUE_LIMIT_NM, TORQUE_LIMIT_NM]
    if payload_kg:
        size = [0.03, 0, 0]
        spec.body("tips_arm").add_geom(
            type=mujoco.mjtGeom.mjGEOM_SPHERE, size=size, mass=payload_kg, contype=0, conaffinity=0
        )
    model = spec.compile()
    model.dof_damping[J] *= damping_scale
    return model


def _object_start(rng) -> np.ndarray:
    """Pusher-v5 reset distribution: at least 0.17 m from the goal."""
    while True:
        xy = np.array([rng.uniform(-0.3, 0.0), rng.uniform(-0.2, 0.2)])
        if np.linalg.norm(xy) > 0.17:
            return xy


def _robot_traits(robot_id: str) -> dict:
    """Unit-to-unit variation, fixed for the life of a robot."""
    rng = np.random.default_rng([7919, int(robot_id[1:])])
    return {
        "damping": rng.uniform(0.85, 1.25, N_JOINTS),
        "resistance": WINDING_OHM * rng.uniform(0.92, 1.08, N_JOINTS),
        "thermal": THERMAL_K_PER_W * rng.uniform(0.9, 1.1, N_JOINTS),
        "current_noise": rng.uniform(0.10, 0.25),
    }


def simulate(plan: RunPlan) -> dict[str, np.ndarray]:
    """Returns arrays of shape (ticks, 7) on the true clock, before logging defects."""
    rng = np.random.default_rng(plan.seed)
    traits = _robot_traits(plan.robot_id)
    policy = PusherPolicy()
    planner_model = _model()
    plant_model = _model(plan.payload_kg, traits["damping"])
    planner, plant = mujoco.MjData(planner_model), mujoco.MjData(plant_model)
    ids = [planner_model.body(n).id for n in ("tips_arm", "object", "goal")]

    # Same closed-loop bandwidth on every joint, from the nominal inertia.
    mujoco.mj_forward(planner_model, planner)
    inertia = np.zeros((planner_model.nv, planner_model.nv))
    mujoco.mj_fullM(planner_model, planner, inertia)
    inertia = np.diag(inertia)[J]
    kp, kd = inertia * SERVO_BANDWIDTH**2, 2 * inertia * SERVO_BANDWIDTH

    n = int(round(plan.duration_s / DT))
    log = {k: np.empty((n, N_JOINTS)) for k in ("q_cmd", "qd_cmd", "tau_cmd", "q_enc")}
    log |= {k: np.empty((n, N_JOINTS)) for k in ("current_a", "torque_nm", "temp_c")}

    temp = np.full(N_JOINTS, plan.ambient_c) + rng.uniform(0, 8, N_JOINTS)
    seen, feedback, current = np.zeros(N_JOINTS), np.zeros(N_JOINTS), np.zeros(N_JOINTS)
    p_temp, p_seen, p_feedback, p_current = (a.ctypes.data for a in (temp, seen, feedback, current))
    previous, velocity = plant.qpos[J].copy(), np.zeros(N_JOINTS)
    action = np.zeros(N_JOINTS)
    bump_ticks = [(int(t / DT), joint, tau) for t, joint, tau in plan.bumps]
    faults = [
        (FAULT_MODES.index(f.mode), f.joint, f.start_s, f.end_s, f.severity) for f in plan.faults
    ]

    with InjectorRig(
        traits["resistance"],
        traits["thermal"],
        np.full(N_JOINTS, HEAT_CAPACITY_J_PER_K),
        plan.ambient_c,
        temp,
        faults,
        plan.seed,
    ) as rig:
        for i in range(n):
            t = i * DT
            phase = i % CYCLE_TICKS

            # Planner: one policy episode, then a smooth move back to the start.
            if phase == 0:
                start = _object_start(rng)
                for data in (planner, plant):
                    data.qpos[-4:-2], data.qpos[-2:] = start, 0.0
                    data.qvel[-4:] = 0.0
                planner.qpos[J] = planner.qvel[J] = 0.0
                mujoco.mj_forward(planner_model, planner)
            if phase < EPISODE_TICKS:
                if phase % POLICY_TICKS == 0:
                    x = planner.xpos
                    obs = [planner.qpos[J], planner.qvel[J], x[ids[0]], x[ids[1]], x[ids[2]]]
                    action = policy(np.concatenate(obs))
                q_cmd, qd_cmd, tau_ff = planner.qpos[J].copy(), planner.qvel[J].copy(), action
                planner.ctrl[:] = action
                mujoco.mj_step(planner_model, planner)
            else:
                if phase == EPISODE_TICKS:
                    q0, v0 = planner.qpos[J].copy(), planner.qvel[J].copy()
                q_cmd, qd_cmd = _homing(q0, v0, (phase - EPISODE_TICKS) / HOMING_TICKS)
                tau_ff = planner_model.dof_damping[J] * qd_cmd

            # Servo: PD on what the encoder reports, plus feed-forward.
            seen[:] = np.round(plant.qpos[J] / ENCODER_STEP_RAD) * ENCODER_STEP_RAD
            rig.encoder(t, DT, p_seen, p_seen)
            velocity += VELOCITY_FILTER * ((seen - previous) / DT - velocity)
            previous[:] = seen
            feedback[:] = kp * (q_cmd - seen) + kd * (qd_cmd - velocity)
            rig.feedback(t, p_feedback, p_feedback)
            tau_cmd = np.clip(tau_ff + feedback, -TORQUE_LIMIT_NM, TORQUE_LIMIT_NM)

            # Motor: the current limit derates when hot, and the magnets weaken.
            headroom = np.clip((DERATE_END_C - temp) / (DERATE_END_C - DERATE_START_C), 0.1, 1.0)
            limit = headroom * TORQUE_LIMIT_NM / KT_NM_PER_A
            current[:] = np.clip(tau_cmd / KT_NM_PER_A, -limit, limit)
            torque = current * KT_NM_PER_A * (1 - 0.001 * (temp - 25.0))
            rig.thermal(t, DT, p_current, p_temp)
            plant.ctrl[:] = torque
            plant.qfrc_applied[J] = 0.0
            for tick, joint, tau in bump_ticks:
                if tick <= i < tick + 50:
                    plant.qfrc_applied[joint] = tau
            mujoco.mj_step(plant_model, plant)

            log["q_cmd"][i], log["qd_cmd"][i], log["tau_cmd"][i] = q_cmd, qd_cmd, tau_cmd
            log["q_enc"][i], log["current_a"][i] = seen, current
            log["torque_nm"][i], log["temp_c"][i] = torque, temp

    log["current_a"] += rng.normal(0, traits["current_noise"], (n, N_JOINTS))
    log["torque_nm"] += rng.normal(0, 0.02, (n, N_JOINTS))
    log["temp_c"] += rng.normal(0, 0.3, (n, N_JOINTS))
    return log


def _homing(q0, v0, s):
    """Cubic Hermite from (q0, v0) to rest at zero, s in [0, 1)."""
    span = HOMING_TICKS * DT
    h00, h10 = 2 * s**3 - 3 * s**2 + 1, s**3 - 2 * s**2 + s
    d00, d10 = 6 * s**2 - 6 * s, 3 * s**2 - 4 * s + 1
    return h00 * q0 + h10 * span * v0, d00 * q0 / span + d10 * v0
