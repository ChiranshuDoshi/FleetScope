from dataclasses import replace

import numpy as np
import pytest

from fleetscope import simulate as sim
from fleetscope.constants import DROPOUT, INSTABILITY, OVERHEAT
from fleetscope.diagnose import Params, detect, fit_baseline
from fleetscope.evaluate import match, summarise
from fleetscope.features import load_run, missed_travel, window_features
from fleetscope.plan import Fault
from fleetscope.storage import Store, write_run


@pytest.fixture(scope="module")
def process(tmp_path_factory, clean_plan):
    """Simulates one run with the given changes and loads it back."""

    def run(correct_skew=True, **changes):
        plan = replace(clean_plan, **changes)
        store = Store(tmp_path_factory.mktemp("store"))
        write_run(store, plan, sim.simulate(plan))
        return load_run(store, plan.run_id, correct_skew)

    return run


@pytest.fixture(scope="module")
def params(process) -> Params:
    p = fit_baseline(window_features(process()))
    p.rule = {OVERHEAT: 3.0, DROPOUT: 10.0, INSTABILITY: 20.0}
    return p


@pytest.mark.parametrize("skew_ms", [-90.0, 25.0, 110.0])
def test_clock_skew_is_measured_and_removed(process, skew_ms):
    run = process(skew_ms=skew_ms)
    assert run.skew_s * 1e3 == pytest.approx(skew_ms, abs=4)
    assert [i.check for i in run.issues] == ["clock_skew"]


def test_skew_estimate_survives_a_frozen_encoder(process):
    run = process(skew_ms=60.0, faults=[Fault(DROPOUT, 3, 5.0, 10.0, 1.0)])
    assert run.skew_s * 1e3 == pytest.approx(60, abs=4)


@pytest.mark.parametrize(
    "unit_error,column",
    [
        ("temp_fahrenheit", "temp_c"),
        ("position_degrees", "q_enc"),
        ("current_milliamps", "current_a"),
    ],
)
def test_unit_errors_are_repaired(process, unit_error, column):
    clean, repaired = process(), process(unit_error=unit_error)
    assert [(i.check, i.column) for i in repaired.issues] == [("unit_error", column)]
    np.testing.assert_allclose(repaired.state[column], clean.state[column], atol=1e-3)


def test_gap_is_reported_and_masked(process):
    run = process(gaps_ms=[(5.0, 300.0)])
    (issue,) = run.issues
    assert issue.check == "gap" and issue.value == pytest.approx(300, abs=1)
    assert (~run.valid).sum() == 150


def test_clean_run_raises_nothing(process, params):
    run = process()
    assert run.issues == []
    assert detect(window_features(run), params) == []


@pytest.mark.parametrize("mode", [OVERHEAT, DROPOUT, INSTABILITY])
def test_severe_fault_is_labelled_with_mode_joint_and_time(process, params, mode):
    run = process(faults=[Fault(mode, 3, 6.0, 12.0, 0.9)])
    (event,) = detect(window_features(run), params)
    assert (event.mode, event.joint) == (mode, 3)
    assert 5.5 < event.start_s < 9.0


def test_ignoring_clock_skew_fakes_encoder_dropouts(process, params):
    """The bug behind docs/clock-skew.md."""
    fixed = detect(window_features(process(skew_ms=90.0)), params)
    broken = detect(window_features(process(correct_skew=False, skew_ms=90.0)), params)
    assert fixed == []
    assert broken and {e.mode for e in broken} == {DROPOUT}


def test_missed_travel_resets_on_new_reading_and_gap():
    command = np.arange(6.0)[:, None]
    encoder = np.array([0, 0, 0, 1, 1, 1.0])[:, None]
    valid = np.array([1, 1, 1, 1, 0, 1], dtype=bool)
    assert missed_travel(encoder, command, valid)[:, 0].tolist() == [0, 1, 2, 0, 0, 0]


def test_params_round_trip(tmp_path, params):
    params.save(tmp_path / "p.json")
    assert Params.load(tmp_path / "p.json") == params


def test_matching_is_one_to_one(process, params):
    (event,) = detect(window_features(process(faults=[Fault(OVERHEAT, 3, 6.0, 14.0, 0.9)])), params)
    fault = {"mode": OVERHEAT, "joint": 3, "start_s": 6.0, "end_s": 14.0}
    wrong_mode = dict(fault, mode=DROPOUT)
    s = summarise(match([event, event], [fault, wrong_mode]))
    counts = (s["true_positives"], s["false_positives"], s["false_negatives"])
    assert counts == (1, 1, 1)
    assert s["precision"] == s["recall"] == 0.5
