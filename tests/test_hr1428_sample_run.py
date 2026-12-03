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


def test_single_household_baseline_total_is_withheld(run_module):
    m = run_module
    # Even when every run is identical, a positive total resting on 1..(min_cell-1)
    # households must be withheld.
    runs = make_runs(m, {r: {"tanf": 1} for r in m.RUNS})
    v = m.reach_tables(runs, reps=5, min_cell=MIN_CELL)["tanf"]
    assert all(t is None for t in v["totals"].values())
    assert v["b_minus_a"] is None


def test_small_cell_state_floor_and_component_suppression(run_module):
    import pandas as pd

    m = run_module
    n_ca, n_ak = 20, 6
    n = n_ca + n_ak
    guide = np.full(n, 17_845.651644, dtype=np.float64)
    # First 4 units hit the floor; simulate float32 rounding above float64 guideline.
    unfloored = np.full(n, 30_000.0, dtype=np.float64)
    unfloored[:4] = 15_000.0
    line_f32 = np.maximum(unfloored, guide).astype(np.float32)
    # Confirm float32 rounding reproduces the old ratio > 1 + 1e-9 pitfall:
    assert float(line_f32[0] / guide[0]) > 1.0 + 1e-9

    frame = pd.DataFrame(
        {
            "line": line_f32,
            "unfloored": unfloored,
            "at_floor": unfloored <= guide,
            "guideline": guide,
            "ratio": line_f32 / guide,
            "size": np.ones(n, dtype=int),
            "weight": np.full(n, 1_000.0),
            "state": ["CA"] * n_ca + ["AK"] * n_ak,
            "household": np.arange(n),
            "fcti": unfloored * 0.4,
            "housing": unfloored * 0.6,
            "child_care": np.zeros(n),
            "esi": np.zeros(n),
            "non_esi": np.zeros(n),
            "medicare": np.zeros(n),
        }
    )
    summary = m.summarize_line(frame, "spm_unit", min_cell=MIN_CELL, reps=10)
    # P1 #6: unfloored comparison catches all 4 floored units despite float32 rounding.
    assert summary["sample_households_at_floor"] == 4
    # P1 #5: floor share, floored line mean and guideline mean withheld (4 < 10).
    assert summary["share_at_floor_unit_weighted"] is None
    assert summary["line_mean_dollars_unit_weighted"] is None
    assert summary["guideline_mean_dollars_unit_weighted"] is None
    # P1 #5: Alaska's person_weight_share withheld (6 < 10), and pooled stats
    # withheld because pooled count is only 6 < 10.
    assert summary["by_state"]["AK"]["person_weight_share"] is None
    assert summary["by_state"]["AK"]["mean_ratio_person_weighted"] is None
    assert summary["by_state"]["CA"]["person_weight_share"] is not None
    assert summary["state_spread"]["pooled_mean_ratio_person_weighted"] is None
    assert summary["state_spread"]["pooled_person_weight_share"] is None
