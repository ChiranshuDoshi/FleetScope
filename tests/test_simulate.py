from dataclasses import replace

import mujoco
import numpy as np
import pytest

from fleetscope import simulate as sim
from fleetscope.constants import DROPOUT, INSTABILITY, OVERHEAT
from fleetscope.plan import Fault, load_config, plan_fleet
from fleetscope.policy import PusherPolicy
from fleetscope.storage import Store, write_run


@pytest.fixture(scope="module")
def healthy(clean_plan):
    return sim.simulate(clean_plan)


def test_policy_pushes_object_towards_goal():
    """The weights are only useful if the converted network still solves the task."""
    policy, model = PusherPolicy(), sim._model()
    ids = [model.body(n).id for n in ("tips_arm", "object", "goal")]
    rng, before, after = np.random.default_rng(0), [], []
    for _ in range(10):
        d = mujoco.MjData(model)
        d.qpos[-4:-2] = sim._object_start(rng)
        mujoco.mj_forward(model, d)
        before.append(np.linalg.norm(d.xpos[ids[1]] - d.xpos[ids[2]]))
        for _ in range(100):
            d.ctrl[:] = policy(np.concatenate([d.qpos[:7], d.qvel[:7], *d.xpos[ids]]))
            mujoco.mj_step(model, d, 25)
        after.append(np.linalg.norm(d.xpos[ids[1]] - d.xpos[ids[2]]))
    assert np.mean(after) < 0.5 * np.mean(before)


def test_plan_is_deterministic_and_split_by_run():
    cfg = load_config()
    a, b = plan_fleet(cfg), plan_fleet(cfg)
    assert [p.to_dict() for p in a] == [p.to_dict() for p in b]
    assert len({p.run_id for p in a}) == cfg["robots"] * cfg["runs_per_robot"]
    assert len({p.robot_id for p in a}) == 10


def test_healthy_arm_tracks_and_stays_cool(healthy):
    error = np.abs(healthy["q_enc"] - healthy["q_cmd"])
    assert np.sqrt((error**2).mean()) < 0.01
    assert healthy["temp_c"].max() < 80


@pytest.mark.parametrize("mode", [OVERHEAT, DROPOUT, INSTABILITY])
def test_fault_changes_its_joint_only_after_onset(clean_plan, healthy, mode):
    faulty = sim.simulate(replace(clean_plan, faults=[Fault(mode, 3, 6.0, 12.0, 1.0)]))
    onset = int(6.0 / sim.DT)
    for column in healthy:
        np.testing.assert_array_equal(faulty[column][:onset], healthy[column][:onset])
    column = "temp_c" if mode == OVERHEAT else "current_a"
    change = np.abs(faulty[column] - healthy[column])[onset:, 3].max()
    assert change > (15 if mode == OVERHEAT else 5)


def test_written_run_applies_logging_defects(tmp_path, clean_plan, healthy):
    plan = replace(clean_plan, gaps_ms=[(5.0, 100.0)], skew_ms=50.0, unit_error="temp_fahrenheit")
    store = Store(tmp_path)
    write_run(store, plan, healthy)
    t_cmd, _ = store.read_stream("command", plan.run_id)
    t_state, state = store.read_stream("state", plan.run_id)
    assert len(t_cmd) - len(t_state) == 50
    assert (t_state[0] - t_cmd[0]) / 1e6 == pytest.approx(50, abs=0.2)
    assert state["temp_c"][0, 0] == pytest.approx(healthy["temp_c"][0, 0] * 1.8 + 32, abs=0.01)
    # The pipeline must not be able to see the answers.
    assert not {"faults", "skew_ms", "unit_error"} & store.read_json("metadata", plan.run_id).keys()
