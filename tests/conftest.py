import copy

import pytest

from fleetscope.plan import load_config, plan_fleet


@pytest.fixture(scope="session")
def clean_plan():
    """A run with no faults, nuisances or logging defects."""
    cfg = copy.deepcopy(load_config())
    cfg["robots"], cfg["runs_per_robot"] = 1, 1
    for section, key in [
        ("faults", "p_faulty"),
        ("nuisance", "p_payload"),
        ("nuisance", "p_bump"),
        ("logging", "p_gap"),
        ("logging", "p_clock_skew"),
        ("logging", "p_unit_error"),
    ]:
        cfg[section][key] = 0.0
    return plan_fleet(cfg)[0]
