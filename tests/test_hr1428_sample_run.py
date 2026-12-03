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
    # Unfloored comparison catches all 4 floored units despite float32 rounding.
    assert summary["sample_households_at_floor"] == 4
    assert summary["share_at_floor_unit_weighted"] is None
    # With 1 <= floor_hh < min_cell, ALL unfloored component means are withheld
    # so neither line_mean, ratio_of_totals, nor mean_ratio_unit_weighted can
    # be combined with component means to recover the 4-household floor lift.
    assert all(v is None for v in summary["components_mean_dollars_unit_weighted"].values())
    assert summary["line_mean_dollars_unit_weighted"] is not None
    assert summary["guideline_mean_dollars_unit_weighted"] is not None
    # Complementary State suppression: AK (6 < 10) alone would be recoverable
    # by subtracting CA from the national total, so CA is absorbed into the pool.
    assert summary["by_state"]["AK"]["person_weight_share"] is None
    assert summary["by_state"]["CA"]["person_weight_share"] is None
    assert summary["state_spread"]["states_shown"] == 0
    assert summary["state_spread"]["states_pooled"] == 2
    assert summary["state_spread"]["pooled_sample_households"] == n
    assert summary["state_spread"]["pooled_mean_ratio_person_weighted"] is not None

    # Markdown renders cleanly even when zero individual States are shown.
    fake_result = {
        "year": 2031,
        "generated_utc": "2026-12-03T00:00Z",
        "min_cell": MIN_CELL,
        "bootstrap_reps": 10,
        "provenance": {"git_commit": "0123456789", "policyengine_us": "2.2.2", "release_sha256": "abc"},
        "sample": {
            "draws": n,
            "households": n,
            "persons": n,
            "households_hit_more_than_once": 0,
            "release_time_period": 2024,
            "kish_effective_n_sample": float(n),
            "kish_effective_n_population": float(n),
            "seed": 1,
        },
        "line_parameters": {"other_basic_goods_factor": 1.2, "member_cap": 6},
        "spm_unit": summary,
        "tax_unit": m.summarize_line(frame, "tax_unit", min_cell=MIN_CELL, reps=10),
        "lookups": {
            "child_care_members_on_state_price": None,
            "child_care_members_on_national_price": None,
            "medicare_members_on_state_ma_pd_price": None,
            "medicare_members_with_no_ma_pd_price": None,
            "non_esi_members_with_zero_benchmark_premium": None,
        },
        "run": {"seconds": 1.0, "peak_rss_gb": 0.1},
    }
    md = m.markdown(fake_result)
    assert "No individual State is shown" in md


def test_complementary_suppression_states_sizes_and_components(run_module):
    import pandas as pd

    m = run_module
    # 3 States: CA (20), NY (12), AK (6) -> AK absorbs NY so CA stays shown and
    # the pooled group (NY + AK) has 18 >= 10 households; AK cannot be recovered.
    n = 38
    guide = np.full(n, 20_000.0)
    fcti = np.full(n, 10_000.0)
    housing = np.full(n, 20_000.0)
    medicare = np.zeros(n)
    medicare[:3] = 5_000.0  # 3 < 10 nonzero households
    child_care = np.zeros(n)
    child_care[3:15] = 4_000.0  # 12 >= 10 nonzero households
    unfloored = fcti + housing + medicare + child_care
    sizes = np.array([1] * 20 + [2] * 14 + [3] * 4)  # size 3 has 4 < 10 hh
    frame = pd.DataFrame(
        {
            "line": unfloored,
            "unfloored": unfloored,
            "at_floor": np.zeros(n, dtype=bool),
            "guideline": guide,
            "ratio": unfloored / guide,
            "size": sizes,
            "weight": np.full(n, 1_000.0),
            "state": ["CA"] * 20 + ["NY"] * 12 + ["AK"] * 6,
            "household": np.arange(n),
            "fcti": fcti,
            "housing": housing,
            "child_care": child_care,
            "esi": np.zeros(n),
            "non_esi": np.zeros(n),
            "medicare": medicare,
        }
    )
    s = m.summarize_line(frame, "spm_unit", min_cell=MIN_CELL, reps=10)
    # State complementary suppression: CA shown, NY + AK pooled (18 hh >= 10).
    assert s["by_state"]["CA"]["mean_ratio_person_weighted"] is not None
    assert s["by_state"]["NY"]["mean_ratio_person_weighted"] is None
    assert s["by_state"]["AK"]["mean_ratio_person_weighted"] is None
    assert s["state_spread"]["pooled_sample_households"] == 18
    # Size complementary suppression: size 3 (4 hh) absorbs size 2 (14 hh).
    assert s["by_size"]["1"]["mean_ratio_unit_weighted"] is not None
    assert s["by_size"]["2"]["mean_ratio_unit_weighted"] is None
    assert s["by_size"]["3"]["mean_ratio_unit_weighted"] is None
    # Component complementary suppression (floor_hh == 0): medicare (3 hh)
    # absorbs child_care (12 hh) so line_mean - sum(shown) rests on 15 >= 10 hh.
    comps = s["components_mean_dollars_unit_weighted"]
    assert comps["medicare"] is None
    assert comps["child_care"] is None
    assert comps["fcti"] is not None and comps["housing"] is not None


def test_four_run_linear_contrast_withheld(run_module):
    m = run_module
    # 30 equally weighted households at $100; A adds $10 to hh 0..9, H adds $20
    # to hh 10..19, B applies both changes plus $7 to hh 20. Every total and
    # pairwise difference is >= 10, but B - A - H + baseline isolates hh 20 ($7).
    n = 30
    base = np.full(n, 100.0)
    a = base.copy()
    a[:10] += 10.0
    h = base.copy()
    h[10:20] += 20.0
    b = base.copy()
    b[:10] += 10.0
    b[10:20] += 20.0
    b[20] += 7.0
    runs = {}
    for name, vals in (("baseline", base), ("flat", a), ("parametric", b), ("household_line", h)):
        run = {p: np.zeros(n) for p in (*m.DOLLARS, *m.COUNTS)}
        run["snap"] = vals
        run["_weight"] = np.full(n, 1_000.0)
        run["_household"] = np.arange(n)
        run["_state"] = np.array(["CA"] * n)
        runs[name] = run
    v = m.reach_tables(runs, reps=10, min_cell=MIN_CELL)["snap"]
    # Confirm every pairwise difference meets MIN_CELL.
    assert all(cnt >= MIN_CELL for cnt in v["households_differing"].values())
    # Publishing baseline, A, B is safe, while H must be withheld so
    # B - A - H + baseline cannot recover the single $7 household.
    assert v["totals"]["baseline"] is not None
    assert v["totals"]["flat"] is not None
    assert v["totals"]["parametric"] is not None
    assert v["totals"]["household_line"] is None
    assert v["b_minus_a"] is not None


def test_non_integer_hyperplane_contrast_withheld(run_module):
    m = run_module
    # 29 households: 10 in (100,110,110), 10 in (100,100,120), 1 in (100,100,107),
    # 8 in (100,100,100). All pairwise diffs >= 10, but -2.2*base + A + B is
    # nonzero on only 9 < 10 households -> B must be withheld.
    n = 29
    base = np.full(n, 100.0)
    a = base.copy()
    a[:10] += 10.0
    b = base.copy()
    b[:10] += 10.0
    b[10:20] += 20.0
    b[20] += 7.0
    runs = {}
    for name, vals in (("baseline", base), ("flat", a), ("parametric", b), ("household_line", base)):
        run = {p: np.zeros(n) for p in (*m.DOLLARS, *m.COUNTS)}
        run["snap"] = vals
        run["_weight"] = np.full(n, 1_000.0)
        run["_household"] = np.arange(n)
        run["_state"] = np.array(["CA"] * n)
        runs[name] = run
    v = m.reach_tables(runs, reps=10, min_cell=MIN_CELL)["snap"]
    assert v["totals"]["parametric"] is None
    assert v["b_minus_a"] is None


def test_small_sample_and_out_of_range_year_rejected(run_module, tmp_path):
    import subprocess
    import sys

    import pandas as pd

    m = run_module
    # Direct unit-level guard in summarize_line and reach_tables.
    small = pd.DataFrame(
        {
            "line": np.full(5, 30_000.0),
            "unfloored": np.full(5, 30_000.0),
            "at_floor": np.zeros(5, dtype=bool),
            "guideline": np.full(5, 15_000.0),
            "ratio": np.full(5, 2.0),
            "size": np.ones(5, dtype=int),
            "weight": np.full(5, 1_000.0),
            "state": ["CA"] * 5,
            "household": np.arange(5),
            "fcti": np.full(5, 12_000.0),
            "housing": np.full(5, 18_000.0),
            "child_care": np.zeros(5),
            "esi": np.zeros(5),
            "non_esi": np.zeros(5),
            "medicare": np.zeros(5),
        }
    )
    with pytest.raises(ValueError, match="below min_cell"):
        m.summarize_line(small, "spm_unit", min_cell=MIN_CELL, reps=5)

    # CLI rejects --households 5 (below default --min-cell 10) and out-of-range
    # --year without writing any files.
    out_prefix = tmp_path / "out"
    for extra_args in (["--households", "5"], ["--year", "2029"], ["--year", "2037"]):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--release", str(tmp_path / "unused.h5"), "--out", str(out_prefix), *extra_args],
            capture_output=True,
            text=True,
        )
        assert proc.returncode != 0
        assert not list(tmp_path.glob("out_*"))


def test_child_care_lookup_diagnostic_catches_field_level_fallback(run_module):
    m = run_module
    # Livingston County, IL (17105) has a county row with blank center_toddler_weekly.
    # A 2-year-old there must count as falling back to the State median, while a
    # 1-year-old in the same county uses the county price.
    n = 12

    class FakeHousehold:
        def __init__(self, values):
            self._values = values

        def __call__(self, var, period):
            return self._values[var]

    class FakePerson:
        def __init__(self, age, hh_values):
            self._age = age
            self.household = FakeHousehold(hh_values)

        def __call__(self, var, period):
            assert var == "age"
            return self._age

    class FakeParams:
        class _P:
            class child_care:
                center_share = 1.0

    class FakeSim:
        def __init__(self, age):
            hh_values = {
                "household_id": np.arange(n),
                "county_fips": np.array(["17105"] * n),
                "state_code_str": np.array(["IL"] * n),
            }
            self.populations = {"person": FakePerson(age, hh_values)}
            self.tax_benefit_system = type("TBS", (), {"parameters": lambda self, _: FakeParams()})()
            self._age = age

        def calculate(self, var, year):
            if var == "person_weight":
                return np.ones(n)
            if var == "hr1428_child_care_member":
                return self._age < 5
            if var in ("hr1428_medicare_member", "hr1428_non_esi_member"):
                return np.zeros(n, dtype=bool)
            if var == "hr1428_benchmark_premium":
                return np.zeros(n)
            raise KeyError(var)

    # Monkey-patch hr._p lookup cleanly via real parameters for the test.
    from policyengine_us import CountryTaxBenefitSystem

    tbs = m.hr1428_household_line_reform()(CountryTaxBenefitSystem())

    sim_toddlers = FakeSim(np.full(n, 2))
    sim_toddlers.tax_benefit_system = tbs
    diag_toddler = m.lookup_diagnostics(sim_toddlers, 2031, min_cell=MIN_CELL)
    assert diag_toddler["child_care_members_on_state_price"] == pytest.approx(1.0)
    assert diag_toddler["child_care_members_on_national_price"] == pytest.approx(0.0)

    sim_infants = FakeSim(np.full(n, 1))
    sim_infants.tax_benefit_system = tbs
    diag_infant = m.lookup_diagnostics(sim_infants, 2031, min_cell=MIN_CELL)
    assert diag_infant["child_care_members_on_state_price"] == pytest.approx(0.0)
    assert diag_infant["child_care_members_on_national_price"] == pytest.approx(0.0)
