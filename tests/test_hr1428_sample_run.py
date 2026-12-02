"""The sample run's small-cell rule, on synthetic arrays (no simulation)."""

import importlib.util
from itertools import combinations
from pathlib import Path

import numpy as np
import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "hr1428_sample_run.py"


@pytest.fixture(scope="module")
def run_module():
    spec = importlib.util.spec_from_file_location("hr1428_sample_run", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


N = 40
MIN_CELL = 10


def make_runs(m, changes):
    """Four runs over N equally weighted households; ``changes`` maps a run to
    {program: number of leading households whose value is raised by 100}."""
    runs = {}
    for name in m.RUNS:
        run = {p: np.zeros(N) for p in (*m.DOLLARS, *m.COUNTS)}
        for program, n in changes.get(name, {}).items():
            run[program][:n] += 100.0
        run["_weight"] = np.full(N, 1_000.0)
        run["_household"] = np.arange(N)
        run["_state"] = np.array(["CA"] * N)
        runs[name] = run
    return runs


def published_gaps_rest_on_enough_households(m, runs, program, totals):
    shown = [r for r in m.RUNS if totals[r] is not None]
    for x, y in combinations(shown, 2):
        n = int(np.sum(np.abs(runs[y][program] - runs[x][program]) > 1e-6))
        if 0 < n < MIN_CELL:
            return False
    return True


def test_b_withheld_when_a_and_b_differ_on_few_households(run_module):
    m = run_module
    runs = make_runs(m, {r: {"tanf": 20} for r in ("household_line", "flat")} | {"parametric": {"tanf": 22}})
    v = m.reach_tables(runs, reps=20, min_cell=MIN_CELL)["tanf"]
    assert v["households_differing"]["flat_vs_parametric"] == 2
    assert v["totals"]["flat"] == 20 * 100 * 1_000
    assert v["totals"]["parametric"] is None  # its gap from A would show 2 households
    assert v["b_minus_a"] is None and v["b_minus_a_se"] is None
    assert published_gaps_rest_on_enough_households(m, runs, "tanf", v["totals"])


def test_b_minus_a_shown_when_enough_households_differ(run_module):
    m = run_module
    runs = make_runs(m, {r: {"snap": 15} for r in ("household_line", "flat")} | {"parametric": {"snap": 27}})
    v = m.reach_tables(runs, reps=20, min_cell=MIN_CELL)["snap"]
    assert v["households_differing"]["flat_vs_parametric"] == 12
    assert v["b_minus_a"] == pytest.approx(12 * 100 * 1_000)
    assert v["b_minus_a_se"] > 0
    assert all(t is not None for t in v["totals"].values())


def test_household_line_withheld_against_baseline_but_a_still_shown(run_module):
    m = run_module
    # H moves 3 households; A and B move 15. A is compared with the published
    # baseline only, so it stays.
    runs = make_runs(m, {"household_line": {"wic": 3}, "flat": {"wic": 15}, "parametric": {"wic": 15}})
    v = m.reach_tables(runs, reps=20, min_cell=MIN_CELL)["wic"]
    assert v["totals"]["household_line"] is None
    assert v["totals"]["flat"] is not None and v["totals"]["parametric"] is not None
    assert v["b_minus_a"] == 0.0
    assert published_gaps_rest_on_enough_households(m, runs, "wic", v["totals"])


def test_every_published_gap_rests_on_enough_households(run_module):
    m = run_module
    rng = np.random.default_rng(0)
    for _ in range(200):
        changes = {r: {"msp": int(rng.integers(0, N))} for r in m.RUNS if r != "baseline"}
        runs = make_runs(m, changes)
        v = m.reach_tables(runs, reps=5, min_cell=MIN_CELL)["msp"]
        assert v["totals"]["baseline"] is not None
        assert published_gaps_rest_on_enough_households(m, runs, "msp", v["totals"])
        if v["b_minus_a"] is not None:
            assert v["totals"]["flat"] is not None and v["totals"]["parametric"] is not None
