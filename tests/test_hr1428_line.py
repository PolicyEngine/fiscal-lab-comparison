"""Hand-built households for the H.R. 1428 household line.

Every test that checks a dollar figure runs on small hand-made tables
(``TABLES`` below), so it fails only when the reform's arithmetic changes,
not when a public data file is rebuilt. ``test_committed_tables`` checks the
committed CSVs separately.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from policyengine_us import CountryTaxBenefitSystem, Simulation
from policyengine_us.parameters.gov.hud.fmr import fair_market_rents

from fiscal_lab_comparison.hr1428_line import (
    PATCHED,
    Tables,
    hr1428_household_line_reform,
    load_tables,
    use_tables,
)
from fiscal_lab_comparison.hr1428_line import reform as hr

YEARS = (2029, 2030, 2031)
CC_COLUMNS = [
    "study_year",
    "center_infant_weekly",
    "center_toddler_weekly",
    "center_preschool_weekly",
    "home_infant_weekly",
    "home_toddler_weekly",
    "home_preschool_weekly",
]
LA = "06037"
TABLES = Tables(
    ce_fcti={n: 5000.0 + 2000.0 * (n - 1) for n in range(1, 9)},
    ce_price_year=2025,
    child_care_county=pd.DataFrame(
        [[2022, 400.0, 350.0, 300.0, 300.0, 280.0, np.nan]],
        columns=CC_COLUMNS,
        index=pd.Index([LA], name="county_fips"),
    ),
    child_care_state=pd.DataFrame(
        [[2021, 300.0, 250.0, 200.0, 200.0, 180.0, 150.0]],
        columns=CC_COLUMNS,
        index=pd.Index(["CA"], name="state"),
    ),
    meps_oop={"esi": 300.0, "marketplace": 500.0, "medicare_advantage": 900.0},
    meps_price_year=2024,
    ma_pd_county=pd.Series({LA: 12.5}),
    ma_pd_state=pd.Series({"CA": 20.0}),
    ma_pd_plan_year=2027,
)


@pytest.fixture(scope="module", autouse=True)
def hand_tables():
    with use_tables(TABLES):
        yield


@pytest.fixture(scope="module")
def systems():
    """Reformed systems built once per assumption set (each takes seconds)."""
    built = {}

    def get(**assumptions):
        key = repr(sorted(assumptions.items()))
        if key not in built:
            built[key] = CountryTaxBenefitSystem(reform=hr1428_household_line_reform(**assumptions))
        return built[key]

    return get


@pytest.fixture(scope="module")
def baseline_system():
    return CountryTaxBenefitSystem()


def situation(people: dict, county=LA, state="CA", marital=None):
    """One household, SPM unit, family and tax unit holding every person.
    ``people`` maps a name to its inputs, each repeated for every year."""

    def each_year(value):
        return {str(y): value for y in YEARS}

    persons = {name: {k: each_year(v) for k, v in inputs.items()} for name, inputs in people.items()}
    names = list(people)
    marital = marital or [[n] for n in names]
    return {
        "people": persons,
        "tax_units": {"t": {"members": names}},
        "spm_units": {"s": {"members": names}},
        "families": {"f": {"members": names}},
        "marital_units": {f"m{i}": {"members": m} for i, m in enumerate(marital)},
        "households": {
            "h": {
                "members": names,
                "state_code": each_year(state),
                "county_fips": each_year(county),
            }
        },
    }


def run(system, sit):
    return Simulation(tax_benefit_system=system, situation=sit)


def cpi(system, year):
    return hr.cpi_u_annual(system.parameters, year)


def moop(system, year):
    return hr.moop_index(system.parameters, year)


def la_fmr(bedrooms: int, fy: int = 2026) -> float:
    row = fair_market_rents[
        (fair_market_rents.county_fips == LA)
        & (fair_market_rents.year == fy)
        & (fair_market_rents.bedrooms == bedrooms)
    ]
    return float(row["value"].iloc[0])


FAMILY = {
    "worker": {"age": 35, "has_esi": True, "employment_income": 30_000},
    "partner": {"age": 33},
    "baby": {"age": 1},
    "grandparent": {"age": 70},
}


# ---------------------------------------------------------------------------
# Each component against a hand calculation
# ---------------------------------------------------------------------------


def test_each_component_matches_hand_calculation(systems):
    system = systems()
    sim = run(system, situation(FAMILY, marital=[["worker", "partner"], ["baby"], ["grandparent"]]))
    y = 2031
    get = lambda v: float(sim.calculate(v, str(y))[0])  # noqa: E731

    to_2031 = cpi(system, y) / cpi(system, 2025)
    assert get("hr1428_spm_unit_fcti") == pytest.approx(11_000 * to_2031 * 1.2, rel=1e-6)

    # 4 people -> 2 bedrooms; FY2026 FMR in 2026 dollars, CPI-U to 2031.
    housing = la_fmr(2) * 12 * cpi(system, y) / cpi(system, 2026) * 1.2
    assert get("hr1428_spm_unit_housing") == pytest.approx(housing, rel=1e-6)

    # Age 1 is an infant: center price, 2022 dollars.
    child_care = 400 * 52 * cpi(system, y) / cpi(system, 2022)
    assert get("hr1428_spm_unit_child_care") == pytest.approx(child_care, rel=1e-6)

    health = moop(system, y) / moop(system, 2024)
    assert get("hr1428_spm_unit_esi") == pytest.approx(300 * health, rel=1e-6)

    premiums = sim.calculate("hr1428_benchmark_premium", str(y))
    non_esi = premiums[1] + premiums[2] + 2 * 500 * health  # partner and baby
    assert get("hr1428_spm_unit_non_esi") == pytest.approx(non_esi, rel=1e-6)

    ma = 12.5 * 12 * cpi(system, y) / cpi(system, 2027)
    assert get("hr1428_spm_unit_medicare") == pytest.approx(ma + 900 * health, rel=1e-6)

    total = sum(
        get(f"hr1428_spm_unit_{c}")
        for c in ("fcti", "housing", "child_care", "esi", "non_esi", "medicare")
    )
    assert get("spm_unit_fpg") == pytest.approx(total, rel=1e-6)
    assert get("tax_unit_fpg") == pytest.approx(total, rel=1e-6)


def test_benchmark_premium_is_age_rated_slcsp(systems):
    system = systems()
    sim = run(system, situation({"a": {"age": 21}, "b": {"age": 64}}))
    base = float(sim.calculate("slcsp_age_0", "2031-01")[0])
    curve = sim.calculate("slcsp_age_curve_multiplier", "2031-01")
    premium = sim.calculate("hr1428_benchmark_premium", "2031")
    np.testing.assert_allclose(premium, base * curve * 12, rtol=1e-6)
    assert premium[1] > premium[0] > 0


@pytest.mark.parametrize(
    "age, column",
    [(0, "center_infant_weekly"), (1, "center_infant_weekly"), (2, "center_toddler_weekly"),
     (3, "center_preschool_weekly"), (4, "center_preschool_weekly"), (5, None)],
)
def test_child_care_age_groups(systems, age, column):
    system = systems()
    sim = run(system, situation({"adult": {"age": 30}, "child": {"age": age}}))
    cost = float(sim.calculate("hr1428_child_care_cost", "2031")[1])
    if column is None:
        assert cost == 0
    else:
        weekly = float(TABLES.child_care_county.loc[LA, column])
        assert cost == pytest.approx(weekly * 52 * cpi(system, 2031) / cpi(system, 2022), rel=1e-6)


def test_child_care_missing_home_price_uses_state_price(systems):
    # Half center, half home. LA (study_year 2022) has no home preschool price,
    # so it takes California's ($150, study_year 2021) uprated from 2021, while
    # center prices stay LA's uprated from 2022.
    system = systems(child_care_center_share=0.5)
    sim = run(system, situation({"adult": {"age": 30}, "baby": {"age": 0}, "kid": {"age": 4}}))
    cost = sim.calculate("hr1428_child_care_cost", "2031")
    from_2022 = cpi(system, 2031) / cpi(system, 2022)
    from_2021 = cpi(system, 2031) / cpi(system, 2021)
    assert cost[1] == pytest.approx((0.5 * 400 + 0.5 * 300) * 52 * from_2022, rel=1e-6)
    assert cost[2] == pytest.approx(
        (0.5 * 300 * from_2022 + 0.5 * 150 * from_2021) * 52, rel=1e-6
    )


def test_child_care_state_fallback(systems):
    system = systems()
    sim = run(system, situation({"adult": {"age": 30}, "baby": {"age": 0}}, county="06001"))
    cost = float(sim.calculate("hr1428_child_care_cost", "2031")[1])
    # Alameda is not in the hand county table: CA's row, in 2021 dollars.
    assert cost == pytest.approx(300 * 52 * cpi(system, 2031) / cpi(system, 2021), rel=1e-6)


def test_child_care_national_fallback(systems):
    # Indiana has no county or State row: the national median, which in the
    # hand tables is LA's 2022 row.
    system = systems()
    sim = run(system, situation({"adult": {"age": 30}, "baby": {"age": 0}}, county="18097", state="IN"))
    cost = float(sim.calculate("hr1428_child_care_cost", "2031")[1])
    assert cost == pytest.approx(400 * 52 * cpi(system, 2031) / cpi(system, 2022), rel=1e-6)


def test_member_cap_of_six(systems):
    system = systems()
    people = {"adult": {"age": 30, "has_esi": True}}
    people.update({f"baby{i}": {"age": 0} for i in range(7)})
    sim = run(system, situation(people))
    one = 400 * 52 * cpi(system, 2031) / cpi(system, 2022)
    assert float(sim.calculate("hr1428_spm_unit_child_care", "2031")[0]) == pytest.approx(6 * one, rel=1e-6)


def test_member_cap_average_can_fall_and_ninth_member_can_add_uncapped_cost(systems):
    # Once a clause's cap of 6 binds, adding a lower-cost 7th member reduces
    # 6 x average cost (a model convention, not monotonicity in headcount).
    system = systems()
    six_infants = {"adult": {"age": 30, "has_esi": True}}
    six_infants.update({f"baby{i}": {"age": 0} for i in range(6)})
    seven_mixed = {**six_infants, "preschooler": {"age": 4}}
    cc6 = float(run(system, situation(six_infants)).calculate("hr1428_spm_unit_child_care", "2031")[0])
    cc7 = float(run(system, situation(seven_mixed)).calculate("hr1428_spm_unit_child_care", "2031")[0])
    assert cc7 < cc6

    # A 9th member in an uncapped category (here a 1st child under 5) still
    # adds child-care cost on top of clause (ii)'s (I)/(II) increment.
    eight_adults = {f"a{i}": {"age": 30, "has_esi": True} for i in range(8)}
    nine_with_baby = {**eight_adults, "baby": {"age": 1}}
    sim8 = run(system, situation(eight_adults))
    sim9 = run(system, situation(nine_with_baby))
    assert float(sim8.calculate("hr1428_spm_unit_child_care", "2031")[0]) == 0
    assert float(sim9.calculate("hr1428_spm_unit_child_care", "2031")[0]) > 0


def test_snap_standard_deduction_six_person_ceiling_with_mixed_coverage(systems):
    # Six included members with ESI plus a seventh in clause (V) (non-ESI):
    # the 6-person reference line scales each component by 6/7 so the deduction
    # cannot include all seven health costs.
    system = systems()
    people = {f"e{i}": {"age": 30, "has_esi": True, "weekly_hours_worked": 30} for i in range(6)}
    people["non_esi"] = {"age": 55, "has_esi": False, "weekly_hours_worked": 30}
    sim = run(system, situation(people))
    month = "2031-01"  # October 1 rule -> 2030 price vintage
    assert int(sim.calculate("snap_unit_size", month)[0]) == 7

    esi_total = float(np.sum(sim.calculate("hr1428_esi_cost", "2030")))
    non_esi_total = float(np.sum(sim.calculate("hr1428_non_esi_cost", "2030")))
    assert esi_total > 0 and non_esi_total > 0

    scaled_members = {"child_care": 0.0, "esi": esi_total * 6 / 7, "non_esi": non_esi_total * 6 / 7, "medicare": 0.0}
    unscaled_members = {"child_care": 0.0, "esi": esi_total, "non_esi": non_esi_total, "medicare": 0.0}
    ref_line = hr.program_line(
        system.parameters, 2030, np.array([LA]), np.array(["CONTIGUOUS_US"]), np.array([6]),
        lambda c: np.array([scaled_members[c]]),
    )[0]
    seven_health_line = hr.program_line(
        system.parameters, 2030, np.array([LA]), np.array(["CONTIGUOUS_US"]), np.array([6]),
        lambda c: np.array([unscaled_members[c]]),
    )[0]
    deduction = float(sim.calculate("snap_standard_deduction", month)[0])
    assert deduction == pytest.approx(hr.SNAP_STD_DEDUCTION_SHARE * ref_line / 12, rel=1e-6)
    assert deduction < hr.SNAP_STD_DEDUCTION_SHARE * seven_health_line / 12


def test_lagged_lines_use_current_snapshot_with_lagged_prices(systems):
    # A household moves from Alameda (06001, state child-care fallback) in 2030
    # to LA (06037, county table) in 2031, and its child turns 5 in 2031.
    # SNAP in 2031-01 (2030 price vintage) must price the 2031 household
    # (LA housing/premiums, age-5 child with $0 child care) on 2030 prices —
    # never mixing LA housing with 2030 Alameda child care.
    system = systems()
    sit = {
        "people": {
            "parent": {
                "age": {"2029": 30, "2030": 31, "2031": 32},
                "has_esi": {"2029": False, "2030": False, "2031": False},
            },
            "child": {
                "age": {"2029": 3, "2030": 4, "2031": 5},
                "has_esi": {"2029": False, "2030": False, "2031": False},
            },
        },
        "tax_units": {"t": {"members": ["parent", "child"]}},
        "spm_units": {"s": {"members": ["parent", "child"]}},
        "families": {"f": {"members": ["parent", "child"]}},
        "marital_units": {"m0": {"members": ["parent"]}, "m1": {"members": ["child"]}},
        "households": {
            "h": {
                "members": ["parent", "child"],
                "state_code": {"2029": "CA", "2030": "CA", "2031": "CA"},
                "county_fips": {"2029": "06001", "2030": "06001", "2031": LA},
            }
        },
    }
    moved = run(system, sit)
    # Reference: an identical 2031 household (already in LA, child age 5)
    # evaluated directly in 2030 -> identical 2030 prices on the 2031 snapshot.
    ref_sit = situation(
        {"parent": {"age": 32, "has_esi": False}, "child": {"age": 5, "has_esi": False}},
        county=LA,
        state="CA",
    )
    ref = run(system, ref_sit)
    expected_2030_line = float(ref.calculate("spm_unit_fpg", "2030")[0])
    assert float(moved.calculate("snap_fpg", "2031-01")[0]) == pytest.approx(expected_2030_line / 12, rel=1e-6)
    assert float(moved.calculate("tanf_fpg", "2031-01")[0]) == pytest.approx(expected_2030_line / 12, rel=1e-6)
    assert float(moved.calculate("tanf_non_cash_fpg", "2031-01")[0]) == pytest.approx(expected_2030_line / 12, rel=1e-6)
    expected_wic = np.ceil(expected_2030_line * float(system.parameters("2031-01-01").gov.usda.school_meals.income.limit.REDUCED))
    assert float(moved.calculate("wic_income_limit", "2031-01")[0]) == pytest.approx(expected_wic, rel=1e-6)
    # In 2031-10 (post-cutover), SNAP switches to the 2031 price vintage.
    expected_2031_line = float(moved.calculate("spm_unit_fpg", "2031")[0])
    assert float(moved.calculate("snap_fpg", "2031-10")[0]) == pytest.approx(expected_2031_line / 12, rel=1e-6)
    assert expected_2031_line > expected_2030_line


def test_aca_onset_in_2031_and_mo_chip_two_vintages(systems, baseline_system):
    # ACA uses the prior year's price schedule (26 U.S.C. 36B), so the
    # household line does not move aca_magi_fraction in 2030 (2029 prices) and
    # switches on in 2031 (2030 prices).
    aca_sit = situation({"adult": {"age": 40, "employment_income": 35_000}})
    reformed, base = run(systems(), aca_sit), run(baseline_system, aca_sit)
    assert float(reformed.calculate("aca_magi_fraction", "2030")[0]) == pytest.approx(
        float(base.calculate("aca_magi_fraction", "2030")[0]), rel=1e-6
    )
    assert float(reformed.calculate("aca_magi_fraction", "2031")[0]) < float(
        base.calculate("aca_magi_fraction", "2031")[0]
    )

    # Mover and coverage-change test: two identical 2031 filers in Los Angeles
    # (06037, age 45, no ESI) must get the exact same 2031 aca_magi_fraction
    # even when one lived in Alameda (06001) with ESI in 2030.
    mover_sit = {
        "people": {
            "adult": {
                "age": {"2029": 43, "2030": 44, "2031": 45},
                "has_esi": {"2029": True, "2030": True, "2031": False},
                "employment_income": {"2029": 50_000, "2030": 50_000, "2031": 50_000},
            }
        },
        "tax_units": {"t": {"members": ["adult"]}},
        "spm_units": {"s": {"members": ["adult"]}},
        "families": {"f": {"members": ["adult"]}},
        "marital_units": {"m": {"members": ["adult"]}},
        "households": {
            "h": {
                "members": ["adult"],
                "state_code": {"2029": "CA", "2030": "CA", "2031": "CA"},
                "county_fips": {"2029": "06001", "2030": "06001", "2031": LA},
            }
        },
    }
    stayer_sit = situation(
        {"adult": {"age": 45, "has_esi": False, "employment_income": 50_000}},
        county=LA,
        state="CA",
    )
    sys_ref = systems()
    mover_sim, stayer_sim = run(sys_ref, mover_sit), run(sys_ref, stayer_sit)
    assert float(mover_sim.calculate("aca_magi_fraction", "2031")[0]) == pytest.approx(
        float(stayer_sim.calculate("aca_magi_fraction", "2031")[0]), rel=1e-6
    )
    # Confirm 2030 tax_unit_fpg genuinely differs between the two households,
    # so relying on tax_unit_fpg(period.last_year) would have failed this check.
    assert float(mover_sim.calculate("tax_unit_fpg", "2030")[0]) != pytest.approx(
        float(stayer_sim.calculate("tax_unit_fpg", "2030")[0]), rel=1e-3
    )

    # Precision parity (flat structural A vs parametric B): casting the ACA
    # override's prior-year line to float32 matches stored tax_unit_fpg so an
    # exact boundary MAGI ($68,780.015625) yields identical aca_magi_fraction
    # and aca_ptc in A and B.
    from policyengine_core.reforms import Reform
    from fiscal_lab_comparison.reforms import hr1428_poverty_line

    boundary_sit = situation(
        {"adult": {"age": 40, "employment_income": 68_780.015625}},
        county=LA,
        state="CA",
    )
    param_sys = Reform.from_dict(hr1428_poverty_line(1.97), country_id="us")(CountryTaxBenefitSystem())
    flat_sim = run(systems(flat_factor=1.97), boundary_sit)
    param_sim = run(param_sys, boundary_sit)
    assert float(flat_sim.calculate("aca_magi_fraction", "2031")[0]) == pytest.approx(
        float(param_sim.calculate("aca_magi_fraction", "2031")[0]), rel=0, abs=1e-7
    )
    assert float(flat_sim.calculate("aca_ptc", "2031")[0]) == pytest.approx(
        float(param_sim.calculate("aca_ptc", "2031")[0]), rel=0, abs=1e-4
    )


def test_alabama_ccsp_and_pell_use_current_snapshot_with_lagged_prices(systems):
    # Two Jefferson County, AL (01073) families identical in 2031 (enrolled,
    # $48,000 wages, no ESI) differing only in 2030 ESI must get identical
    # 2031-01 Alabama CCSP eligibility and weekly copay.
    def al_family(esi_2030: bool):
        return {
            "people": {
                "parent": {
                    "age": {"2029": 30, "2030": 31, "2031": 32},
                    "has_esi": {"2029": esi_2030, "2030": esi_2030, "2031": False},
                    "employment_income": {"2029": 48_000, "2030": 48_000, "2031": 48_000},
                },
                "child": {
                    "age": {"2029": 1, "2030": 2, "2031": 3},
                    "has_esi": {"2029": esi_2030, "2030": esi_2030, "2031": False},
                },
            },
            "tax_units": {"t": {"members": ["parent", "child"]}},
            "spm_units": {
                "s": {
                    "members": ["parent", "child"],
                    "al_ccsp_enrolled": {"2029": True, "2030": True, "2031": True},
                }
            },
            "families": {"f": {"members": ["parent", "child"]}},
            "marital_units": {"m0": {"members": ["parent"]}, "m1": {"members": ["child"]}},
            "households": {
                "h": {
                    "members": ["parent", "child"],
                    "state_code": {"2029": "AL", "2030": "AL", "2031": "AL"},
                    "county_fips": {"2029": "01073", "2030": "01073", "2031": "01073"},
                }
            },
        }

    sys_ref = systems()
    sim_esi, sim_no_esi = run(sys_ref, al_family(True)), run(sys_ref, al_family(False))
    # Confirm 2030 spm_unit_fpg genuinely differs between the two families.
    assert float(sim_esi.calculate("spm_unit_fpg", "2030")[0]) != pytest.approx(
        float(sim_no_esi.calculate("spm_unit_fpg", "2030")[0]), rel=1e-3
    )
    assert bool(sim_esi.calculate("al_ccsp_income_eligible", "2031-01")[0]) == bool(
        sim_no_esi.calculate("al_ccsp_income_eligible", "2031-01")[0]
    )
    assert float(sim_esi.calculate("al_ccsp_weekly_copay_per_child", "2031-01")[0]) == pytest.approx(
        float(sim_no_esi.calculate("al_ccsp_weekly_copay_per_child", "2031-01")[0]), rel=1e-6
    )

    # Pell Grant (t - 2 vintage): identical 2032 students in LA differing only
    # in 2030 county/ESI must get identical 2032 pell_grant_eligibility_type.
    def pell_student(county_2030: str, esi_2030: bool):
        return {
            "people": {
                "student": {
                    "age": {"2030": 20, "2031": 21, "2032": 22},
                    "has_esi": {"2030": esi_2030, "2031": False, "2032": False},
                    "employment_income": {"2030": 45_000, "2031": 45_000, "2032": 45_000},
                }
            },
            "tax_units": {"t": {"members": ["student"]}},
            "spm_units": {"s": {"members": ["student"]}},
            "families": {"f": {"members": ["student"]}},
            "marital_units": {"m0": {"members": ["student"]}},
            "households": {
                "h": {
                    "members": ["student"],
                    "state_code": {"2030": "CA", "2031": "CA", "2032": "CA"},
                    "county_fips": {"2030": county_2030, "2031": LA, "2032": LA},
                }
            },
        }

    p_moved = run(sys_ref, pell_student("06001", True))
    p_stayed = run(sys_ref, pell_student(LA, False))
    assert p_moved.calculate("pell_grant_eligibility_type", "2032")[0] == p_stayed.calculate(
        "pell_grant_eligibility_type", "2032"
    )[0]

    # Missouri CHIP premium uses two guideline vintages in 2031-01..2031-06:
    # 2031 line for income recovery and 2030 line for the July-issue chart
    # tier boundaries; in 2031-07 both use 2031.
    mo_sit = situation(
        {"parent": {"age": 35, "employment_income": 60_000}, "child": {"age": 8}},
        county="29189",
        state="MO",
    )
    mo_ref = run(systems(), mo_sit)
    line_2030 = float(mo_ref.calculate("tax_unit_fpg", "2030")[0])
    line_2031 = float(mo_ref.calculate("tax_unit_fpg", "2031")[0])
    assert line_2031 > line_2030
    # Verify exact Missouri tier-2 boundary (1.85 FPL, well above child
    # Medicaid eligibility) shifts between 2031-06 and 2031-07.
    p_chip = systems().parameters("2031-06-01").gov.states.mo.hhs.chip.premium
    t2_jun = np.ceil(np.round((line_2030 / 12) * float(p_chip.fpl_floor.tier_2), 2))
    t2_jul = np.ceil(np.round((line_2031 / 12) * float(p_chip.fpl_floor.tier_2), 2))
    assert t2_jul > t2_jun
    # Place annual MAGI right between the June and July tier-2 floors so the
    # June chart charges tier 2 while the July chart drops to tier 1.
    mid_monthly = 0.5 * (t2_jun + t2_jul)
    mid_sit = situation(
        {"parent": {"age": 35, "employment_income": float(mid_monthly * 12)}, "child": {"age": 8}},
        county="29189",
        state="MO",
    )
    mid_sim = run(systems(), mid_sit)
    assert bool(mid_sim.calculate("is_chip_eligible", "2031")[1])
    assert float(mid_sim.calculate("mo_chip_premium", "2031-06")[0]) == pytest.approx(
        float(p_chip.tier_2.calc(2)), rel=1e-6
    )
    assert float(mid_sim.calculate("mo_chip_premium", "2031-07")[0]) == pytest.approx(
        float(p_chip.tier_1.calc(2)), rel=1e-6
    )
    assert float(mid_sim.calculate("mo_chip_premium", "2031-06")[0]) > float(
        mid_sim.calculate("mo_chip_premium", "2031-07")[0]
    )


def test_magi_medicaid_prices_cohabitating_separate_spouses_equally(systems, baseline_system):
    # Two cohabitating spouses filing separately (distinct tax units, one
    # marital unit) have the same two-person MAGI Medicaid household and must
    # get the same two-person Medicaid line (pricing both spouses), and VA's
    # dollar-limit conversion must cancel identically.
    def each_year(value):
        return {str(y): value for y in YEARS}

    sit = {
        "people": {
            "spouse_a": {"age": each_year(35), "has_esi": each_year(True), "employment_income": each_year(10_000)},
            "spouse_b": {"age": each_year(60), "has_esi": each_year(False), "employment_income": each_year(10_000)},
        },
        "tax_units": {
            "tu_a": {"members": ["spouse_a"], "cohabitating_spouses": each_year(True)},
            "tu_b": {"members": ["spouse_b"], "cohabitating_spouses": each_year(True)},
        },
        "spm_units": {"s": {"members": ["spouse_a", "spouse_b"]}},
        "families": {"f": {"members": ["spouse_a", "spouse_b"]}},
        "marital_units": {"m0": {"members": ["spouse_a", "spouse_b"]}},
        "households": {
            "h": {
                "members": ["spouse_a", "spouse_b"],
                "state_code": each_year("VA"),
                "county_fips": each_year("51059"),
            }
        },
    }
    system = systems()
    sim = run(system, sit)
    base = run(baseline_system, sit)
    sizes = sim.calculate("medicaid_household_size", "2031")
    assert list(sizes) == [2, 2]
    levels = sim.calculate("medicaid_income_level", "2031")
    # Identical household income and identical 2-person MAGI line -> identical ratio.
    assert float(levels[0]) == pytest.approx(float(levels[1]), rel=1e-6)
    # Check against the exact 2-person line pricing BOTH spouses.
    both = {
        c: float(np.sum(sim.calculate(f"hr1428_{c}_cost", "2031"))) for c in hr.MEMBER_COMPONENTS
    }
    expected_line = hr.program_line(
        system.parameters, 2031, np.array(["51059"]), np.array(["CONTIGUOUS_US"]), np.array([2]),
        lambda c: np.array([both[c]]),
    )[0]
    income = float(sim.calculate("medicaid_household_income", "2031")[0])
    assert float(levels[0]) == pytest.approx(income / expected_line, rel=1e-5)
    # VA LIFC dollar limit must survive on the exact same denominator.
    va_new = sim.calculate("va_medicaid_lifc_income_limit", "2031")
    va_old = base.calculate("va_medicaid_lifc_income_limit", "2031")
    old_line = float(hr.guideline(baseline_system.parameters, 2031, np.array(["CONTIGUOUS_US"]), np.array([2]))[0])
    assert float(va_new[0]) == pytest.approx(float(va_new[1]), rel=1e-6)
    assert float(va_new[0]) * expected_line == pytest.approx(float(va_old[0]) * old_line, rel=1e-5)


def test_magi_medicaid_non_filer_and_external_claimant(systems):
    def each_year(value):
        return {str(y): value for y in YEARS}

    # 1. Non-filer family rules: parent + child in separate tax units where
    # neither files; both fall under non-filer family rules and share the
    # 2-person family line pricing both members.
    non_filer_sit = {
        "people": {
            "parent": {
                "age": each_year(32),
                "has_esi": each_year(True),
                "employment_income": each_year(4_000),
                "is_parent": each_year(True),
                "is_tax_unit_dependent": each_year(False),
            },
            "child": {
                "age": each_year(6),
                "has_esi": each_year(False),
                "employment_income": each_year(0),
                "is_tax_unit_dependent": each_year(False),
            },
        },
        "tax_units": {
            "tu_p": {"members": ["parent"], "tax_unit_is_filer": each_year(False)},
            "tu_c": {"members": ["child"], "tax_unit_is_filer": each_year(False)},
        },
        "spm_units": {"s": {"members": ["parent", "child"]}},
        "families": {"f": {"members": ["parent", "child"]}},
        "marital_units": {"m0": {"members": ["parent"]}, "m1": {"members": ["child"]}},
        "households": {
            "h": {
                "members": ["parent", "child"],
                "state_code": each_year("CA"),
                "county_fips": each_year(LA),
            }
        },
    }
    system = systems()
    nf_sim = run(system, non_filer_sit)
    assert list(nf_sim.calculate("medicaid_uses_non_filer_rules", "2031").astype(bool)) == [True, True]
    assert list(nf_sim.calculate("medicaid_household_size", "2031")) == [2, 2]
    nf_both = {
        c: float(np.sum(nf_sim.calculate(f"hr1428_{c}_cost", "2031"))) for c in hr.MEMBER_COMPONENTS
    }
    nf_line = hr.program_line(
        system.parameters, 2031, np.array([LA]), np.array(["CONTIGUOUS_US"]), np.array([2]),
        lambda c: np.array([nf_both[c]]),
    )[0]
    nf_levels = nf_sim.calculate("medicaid_income_level", "2031")
    nf_income = nf_sim.calculate("medicaid_household_income", "2031")
    for idx in (0, 1):
        assert float(nf_levels[idx]) == pytest.approx(float(nf_income[idx]) / nf_line, rel=1e-5)

    # 2. Externally claimed dependent: parent claims a dependent who sits in a
    # separate tax unit; both the parent and the dependent get the 2-person
    # claimant MAGI Medicaid line pricing both individuals.
    ext_sit = {
        "people": {
            "parent": {
                "age": each_year(40),
                "has_esi": each_year(True),
                "employment_income": each_year(30_000),
            },
            "dep": {
                "age": each_year(16),
                "has_esi": each_year(False),
                "employment_income": each_year(0),
                "claimed_as_dependent_on_another_return": each_year(True),
                "medicaid_claiming_tax_unit_id": each_year(1),
            },
        },
        "tax_units": {
            "tu_p": {"members": ["parent"], "tax_unit_id": each_year(1)},
            "tu_d": {"members": ["dep"], "tax_unit_id": each_year(2)},
        },
        "spm_units": {"s": {"members": ["parent", "dep"]}},
        "families": {"f": {"members": ["parent", "dep"]}},
        "marital_units": {"m0": {"members": ["parent"]}, "m1": {"members": ["dep"]}},
        "households": {
            "h": {
                "members": ["parent", "dep"],
                "state_code": each_year("CA"),
                "county_fips": each_year(LA),
            }
        },
    }
    ext_sim = run(system, ext_sit)
    assert bool(ext_sim.calculate("medicaid_has_known_claiming_tax_unit", "2031")[1])
    assert not bool(ext_sim.calculate("medicaid_uses_non_filer_rules", "2031")[1])
    assert list(ext_sim.calculate("medicaid_household_size", "2031")) == [2, 2]
    ext_both = {
        c: float(np.sum(ext_sim.calculate(f"hr1428_{c}_cost", "2031"))) for c in hr.MEMBER_COMPONENTS
    }
    ext_line = hr.program_line(
        system.parameters, 2031, np.array([LA]), np.array(["CONTIGUOUS_US"]), np.array([2]),
        lambda c: np.array([ext_both[c]]),
    )[0]
    ext_levels = ext_sim.calculate("medicaid_income_level", "2031")
    ext_income = ext_sim.calculate("medicaid_household_income", "2031")
    for idx in (0, 1):
        assert float(ext_levels[idx]) == pytest.approx(float(ext_income[idx]) / ext_line, rel=1e-5)


# ---------------------------------------------------------------------------
# Coverage categories, clauses (IV)-(VI)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("both, expected", [(True, (True, True, False)), (False, (False, True, False))])
def test_esi_and_medicare_overlap(systems, both, expected):
    system = systems(esi_and_medicare_in_both=both)
    sim = run(system, situation({"retiree": {"age": 70, "has_esi": True}}))
    flags = tuple(
        bool(sim.calculate(v, "2031")[0])
        for v in ("hr1428_esi_member", "hr1428_medicare_member", "hr1428_non_esi_member")
    )
    assert flags == expected


def test_coverage_partition_for_simple_cases(systems):
    sim = run(systems(), situation({
        "esi": {"age": 40, "has_esi": True},
        "uninsured": {"age": 40},
        "senior": {"age": 70},
    }))
    esi = sim.calculate("hr1428_esi_member", "2031")
    non = sim.calculate("hr1428_non_esi_member", "2031")
    med = sim.calculate("hr1428_medicare_member", "2031")
    assert list(esi) == [True, False, False]
    assert list(non) == [False, True, False]
    assert list(med) == [False, False, True]


def test_part_b_switch(systems):
    off = run(systems(), situation({"senior": {"age": 70}}))
    on = run(systems(include_part_b_premium=True), situation({"senior": {"age": 70}}))
    gap = float(on.calculate("hr1428_medicare_cost", "2031")[0]) - float(
        off.calculate("hr1428_medicare_cost", "2031")[0]
    )
    part_b = float(on.calculate("base_part_b_premium", "2031")[0])
    assert gap == pytest.approx(part_b * moop(off.tax_benefit_system, 2031) / moop(off.tax_benefit_system, 2026), rel=1e-6)
    assert gap > 0


# ---------------------------------------------------------------------------
# Floor, size above 8, assumptions
# ---------------------------------------------------------------------------


def test_floor_binds_when_basket_is_below_guideline(systems):
    tiny = Tables(**{**TABLES.__dict__, "ce_fcti": {n: 1.0 for n in range(1, 9)},
                     "meps_oop": {"esi": 0.0, "marketplace": 0.0, "medicare_advantage": 0.0}})
    people = {"a": {"age": 40, "has_esi": True}, "b": {"age": 40, "has_esi": True}}
    no_rent = {"housing": {2: 0.0}}
    with use_tables(tiny):
        # Rent scaled to 0 and $1 of other goods: the basket is about $3.
        floored = run(systems(economies_of_scale=no_rent), situation(people))
        raw = run(systems(economies_of_scale=no_rent, floor_applies=False), situation(people))
        guideline = float(floored.calculate("hr1428_spm_unit_guideline", "2031")[0])
        assert float(floored.calculate("spm_unit_fpg", "2031")[0]) == pytest.approx(guideline)
        assert float(raw.calculate("spm_unit_fpg", "2031")[0]) < 10


def test_size_above_eight_adds_average_increment(systems):
    p = systems().parameters
    parts = {n: hr.size_part(p, 2031, np.array([LA]), np.array([n])) for n in (1, 8, 10)}
    for key in ("fcti", "housing"):
        step = (parts[8][key][0] - parts[1][key][0]) / 7
        assert parts[10][key][0] == pytest.approx(parts[8][key][0] + 2 * step, rel=1e-9)


def test_bedroom_and_factor_assumptions(systems):
    p_default = systems().parameters
    p_studio = systems(bedrooms={1: 0}, other_basic_goods_factor=1.5).parameters
    one = np.array([LA])
    default = hr.size_part(p_default, 2031, one, np.array([1]))
    studio = hr.size_part(p_studio, 2031, one, np.array([1]))
    to_2031 = cpi(systems(), 2031) / cpi(systems(), 2026)
    assert default["housing"][0] == pytest.approx(la_fmr(1) * 12 * to_2031 * 1.2, rel=1e-6)
    assert studio["housing"][0] == pytest.approx(la_fmr(0) * 12 * to_2031 * 1.5, rel=1e-6)
    assert studio["fcti"][0] == pytest.approx(default["fcti"][0] / 1.2 * 1.5, rel=1e-9)


def test_economies_of_scale_multiplier(systems):
    plain = run(systems(), situation(FAMILY))
    scaled = run(systems(economies_of_scale={"housing": {4: 0.9}, "esi": {4: 2.0}}), situation(FAMILY))
    for component, factor in (("housing", 0.9), ("esi", 2.0), ("fcti", 1.0)):
        a = float(plain.calculate(f"hr1428_spm_unit_{component}", "2031")[0])
        b = float(scaled.calculate(f"hr1428_spm_unit_{component}", "2031")[0])
        assert b == pytest.approx(a * factor, rel=1e-6)


# ---------------------------------------------------------------------------
# Timing: nothing moves before the line takes effect
# ---------------------------------------------------------------------------

ANNUAL = [name for name, (base, _, _) in PATCHED.items() if base.definition_period == "year"]
MONTHLY = [name for name, (base, _, _) in PATCHED.items() if base.definition_period == "month"]


def _states():
    # One household per state that a patched state variable covers.
    return {"CA": "06037", "VA": "51059", "MO": "29189", "AL": "01073"}


@pytest.mark.parametrize("state", list(_states()))
def test_every_patched_variable_equals_baseline_in_2029(systems, baseline_system, state):
    sit = situation(FAMILY, county=_states()[state], state=state,
                    marital=[["worker", "partner"], ["baby"], ["grandparent"]])
    reformed, base = run(systems(), sit), run(baseline_system, sit)
    for name in ANNUAL:
        got, exp = reformed.calculate(name, "2029"), base.calculate(name, "2029")
        if hasattr(got, "possible_values"):
            assert np.all(got == exp), name
        else:
            np.testing.assert_allclose(got, exp, err_msg=name)
    for name in MONTHLY:
        # Monthly readers switch at their own vintage dates in 2030
        # (test_snap_and_wic_switch_on_at_their_vintage_dates).
        for month in ("2029-01", "2029-06", "2029-12"):
            got, exp = reformed.calculate(name, month), base.calculate(name, month)
            np.testing.assert_allclose(got, exp, err_msg=f"{name} {month}")


def test_snap_and_wic_switch_on_at_their_vintage_dates(systems, baseline_system):
    sit = situation(FAMILY, marital=[["worker", "partner"], ["baby"], ["grandparent"]])
    reformed, base = run(systems(), sit), run(baseline_system, sit)
    for name, same, moved in (
        ("snap_fpg", "2030-09", "2030-10"),
        ("tanf_fpg", "2030-09", "2030-10"),
        ("snap_standard_deduction", "2030-09", "2030-10"),
        ("wic_income_limit", "2030-06", "2030-07"),
    ):
        assert float(reformed.calculate(name, same)[0]) == pytest.approx(float(base.calculate(name, same)[0])), name
        assert float(reformed.calculate(name, moved)[0]) > float(base.calculate(name, moved)[0]), name


def test_snap_uses_the_household_line(systems):
    sim = run(systems(), situation(FAMILY, marital=[["worker", "partner"], ["baby"], ["grandparent"]]))
    line_2030 = float(sim.calculate("spm_unit_fpg", "2030")[0])
    assert float(sim.calculate("snap_fpg", "2031-01")[0]) == pytest.approx(line_2030 / 12, rel=1e-6)
    deduction = float(sim.calculate("snap_standard_deduction", "2031-01")[0])
    assert deduction == pytest.approx(0.0831 * line_2030 / 12, rel=1e-6)



def test_snap_unit_line_prices_only_snap_unit_members(systems):
    # An undocumented adult is outside the SNAP unit: snap_unit_size leaves
    # them out, so their benchmark premium must not enter the SNAP line.
    people = {
        "parent": {"age": 30, "employment_income": 20_000},
        "partner": {"age": 40, "immigration_status": "UNDOCUMENTED"},
        "baby": {"age": 1},
    }
    system = systems()
    sim = run(system, situation(people, marital=[["parent", "partner"], ["baby"]]))
    month = "2031-01"  # October 1 rule: the 2030 line
    excluded = sim.calculate("is_snap_excluded_member", month).astype(bool)
    assert list(excluded) == [False, True, False]
    assert int(sim.calculate("snap_unit_size", month)[0]) == 2

    def totals(mask):
        return {
            c: float(np.sum(sim.calculate(f"hr1428_{c}_cost", "2030")[mask])) for c in hr.MEMBER_COMPONENTS
        }

    def line(mask):
        own = totals(mask)
        return hr.program_line(
            system.parameters, 2030, np.array([LA]), np.array(["CONTIGUOUS_US"]), np.array([2]),
            lambda c: np.array([own[c]]),
        )[0]

    snap_unit, everyone = line(~excluded), line(np.ones(3, dtype=bool))
    assert totals(excluded)["non_esi"] > 0  # the excluded adult has a premium to leave out
    assert snap_unit < everyone
    assert float(sim.calculate("snap_fpg", month)[0]) == pytest.approx(snap_unit / 12, rel=1e-6)
    assert float(sim.calculate("tanf_non_cash_fpg", month)[0]) == pytest.approx(snap_unit / 12, rel=1e-6)
    # TANF keeps the whole SPM unit, as policyengine-us sizes it.
    assert float(sim.calculate("tanf_fpg", month)[0]) == pytest.approx(
        float(sim.calculate("spm_unit_fpg", "2030")[0]) / 12, rel=1e-6
    )


def test_tanf_non_cash_switches_at_each_state_cutover(systems, baseline_system):
    # Washington's BBCE limit takes the new year's guideline from April.
    sit = situation(FAMILY, county="53033", state="WA", marital=[["worker", "partner"], ["baby"], ["grandparent"]])
    reformed, base = run(systems(), sit), run(baseline_system, sit)
    assert float(reformed.calculate("tanf_non_cash_fpg", "2030-03")[0]) == pytest.approx(
        float(base.calculate("tanf_non_cash_fpg", "2030-03")[0])
    )
    line_2030 = float(reformed.calculate("spm_unit_fpg", "2030")[0])
    assert int(reformed.calculate("snap_unit_size", "2030-04")[0]) == 4
    assert float(reformed.calculate("tanf_non_cash_fpg", "2030-04")[0]) == pytest.approx(line_2030 / 12, rel=1e-6)


def test_ten_person_unit_end_to_end(systems):
    # Two adults and eight school-age children: sizes above 8 add the average
    # increment of (I) and (II); no child care or Medicare.
    people = {"a1": {"age": 40, "has_esi": True}, "a2": {"age": 38, "has_esi": True}}
    people |= {f"k{i}": {"age": 6 + i, "has_esi": True} for i in range(8)}
    system = systems()
    sim = run(system, situation(people))
    y = 2031
    get = lambda v: float(sim.calculate(v, str(y))[0])  # noqa: E731
    assert get("spm_unit_size") == 10
    to_2031 = cpi(system, y) / cpi(system, 2025)
    s1, s8 = 5_000, 19_000  # hand CE
    assert get("hr1428_spm_unit_fcti") == pytest.approx((s8 + 2 * (s8 - s1) / 7) * to_2031 * 1.2, rel=1e-6)
    h1, h8 = la_fmr(1), la_fmr(4)  # sizes 1 and 8 -> 1 and 4 bedrooms
    housing = (h8 + 2 * (h8 - h1) / 7) * 12 * cpi(system, y) / cpi(system, 2026) * 1.2
    assert get("hr1428_spm_unit_housing") == pytest.approx(housing, rel=1e-6)
    # Ten members on employer coverage: capped at 6 x the average cost.
    health = moop(system, y) / moop(system, 2024)
    assert get("hr1428_spm_unit_esi") == pytest.approx(6 * 300 * health, rel=1e-6)
    assert get("hr1428_spm_unit_child_care") == 0


def test_alaska_medicare_member_without_ma_pd_price(systems):
    # No MA-PD price for the county or the State: the premium is $0 and only
    # the MEPS median remains; the floor is Alaska's guideline.
    system = systems()
    sim = run(system, situation({"elder": {"age": 70}}, county="02020", state="AK"))
    y = 2031
    health = moop(system, y) / moop(system, 2024)
    assert float(sim.calculate("hr1428_medicare_cost", str(y))[0]) == pytest.approx(900 * health, rel=1e-6)
    floor = hr.guideline(system.parameters, y, np.array(["AK"]), np.array([1]))[0]
    assert float(sim.calculate("spm_unit_fpg", str(y))[0]) >= floor
    assert float(sim.calculate("hr1428_spm_unit_guideline", str(y))[0]) == pytest.approx(floor)

def test_each_component_grows_from_2030_to_2031(systems):
    sim = run(systems(), situation(FAMILY, marital=[["worker", "partner"], ["baby"], ["grandparent"]]))
    for component in hr.COMPONENTS:
        v30 = float(sim.calculate(f"hr1428_spm_unit_{component}", "2030")[0])
        v31 = float(sim.calculate(f"hr1428_spm_unit_{component}", "2031")[0])
        assert v31 > v30 > 0, component


# ---------------------------------------------------------------------------
# The helper-call replays use the same line as their partners
# ---------------------------------------------------------------------------


def test_medicaid_ratio_uses_the_tax_unit_line(systems):
    sim = run(systems(), situation({"parent": {"age": 30, "employment_income": 20_000}, "kid": {"age": 6}}))
    level = float(sim.calculate("tax_unit_medicaid_income_level", "2031")[0])
    magi = float(sim.calculate("medicaid_magi", "2031")[0])
    line = float(sim.calculate("tax_unit_fpg", "2031")[0])
    assert level == pytest.approx(magi / line, rel=1e-5)


def test_virginia_limit_keeps_its_dollar_value(systems, baseline_system):
    # VA LIFC converts a dollar limit to a ratio; limit x line must equal the
    # dollar limit under both lines.
    sit = situation({"parent": {"age": 30, "employment_income": 5_000}, "kid": {"age": 6}},
                    county="51059", state="VA")
    reformed, base = run(systems(), sit), run(baseline_system, sit)
    ratio_new = float(reformed.calculate("va_medicaid_lifc_income_limit", "2031")[0])
    ratio_old = float(base.calculate("va_medicaid_lifc_income_limit", "2031")[0])
    size = float(base.calculate("medicaid_household_size", "2031")[0])
    old_line = float(hr.guideline(baseline_system.parameters, 2031, np.array(["CONTIGUOUS_US"]), np.array([size]))[0])
    new_line = float(reformed.calculate("tax_unit_fpg", "2031")[0])
    assert ratio_new * new_line == pytest.approx(ratio_old * old_line, rel=1e-5)


def test_msp_line_uses_couple_size_with_own_costs(systems):
    # A Medicare-eligible grandparent in a married couple's SPM unit.
    # policyengine-us sizes msp_fpg from the SPM unit's married flag (2), and
    # the reform keeps that size but prices only the grandparent's own
    # marital unit: a deliberate choice, pinned here.
    system = systems()
    sim = run(system, situation(FAMILY, marital=[["worker", "partner"], ["baby"], ["grandparent"]]))
    assert bool(sim.calculate("spm_unit_is_married", "2031")[0])
    own = {c: float(sim.calculate(f"hr1428_{c}_cost", "2031")[3]) for c in hr.MEMBER_COMPONENTS}
    expected = hr.program_line(
        system.parameters, 2031, np.array([LA]), np.array(["CONTIGUOUS_US"]), np.array([2]),
        lambda c: np.array([own[c]]),
    )[0]
    assert float(sim.calculate("msp_fpg", "2031")[3]) == pytest.approx(expected, rel=1e-6)


def test_flat_factor_mode_scales_today_guideline(systems, baseline_system):
    sit = situation(FAMILY, marital=[["worker", "partner"], ["baby"], ["grandparent"]])
    flat, base = run(systems(flat_factor=1.97), sit), run(baseline_system, sit)
    for name in ("spm_unit_fpg", "tax_unit_fpg"):
        assert float(flat.calculate(name, "2031")[0]) == pytest.approx(1.97 * float(base.calculate(name, "2031")[0]), rel=1e-6)


# ---------------------------------------------------------------------------
# Invariants over many inputs
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def default_parameters(systems):
    return systems().parameters


@settings(max_examples=200, deadline=None)
@given(
    size=st.integers(1, 14),
    members=st.lists(st.floats(0, 50_000), min_size=4, max_size=4),
    county=st.sampled_from([LA, "36061", "48453", "01001", "99999"]),
)
def test_line_never_below_guideline(default_parameters, size, members, county):
    totals = dict(zip(hr.MEMBER_COMPONENTS, members))
    with use_tables(TABLES):
        line = hr.program_line(
            default_parameters, 2031, np.array([county]), np.array(["CONTIGUOUS_US"]),
            np.array([size]), lambda c: np.array([totals[c]]),
        )
        floor = hr.guideline(default_parameters, 2031, np.array(["CONTIGUOUS_US"]), np.array([size]))
    assert line[0] >= floor[0]


@settings(max_examples=100, deadline=None)
@given(size=st.integers(1, 13), county=st.sampled_from([LA, "36061", "48453", "01001"]))
def test_size_part_never_falls_with_size(default_parameters, size, county):
    with use_tables(TABLES):
        small = hr.size_part(default_parameters, 2031, np.array([county]), np.array([size]))
        large = hr.size_part(default_parameters, 2031, np.array([county]), np.array([size + 1]))
    assert sum(large.values())[0] >= sum(small.values())[0]


@settings(max_examples=100, deadline=None)
@given(extra=st.floats(0, 40_000), base=st.floats(0, 40_000), size=st.integers(1, 10))
def test_more_member_cost_never_lowers_the_line(default_parameters, extra, base, size):
    def line(child_care):
        totals = {"child_care": child_care, "esi": 0.0, "non_esi": base, "medicare": 0.0}
        return hr.program_line(
            default_parameters, 2031, np.array([LA]), np.array(["CONTIGUOUS_US"]),
            np.array([size]), lambda c: np.array([totals[c]]),
        )[0]

    with use_tables(TABLES):
        assert line(extra) >= line(0.0)


# ---------------------------------------------------------------------------
# The committed tables
# ---------------------------------------------------------------------------


def test_committed_tables():
    tables = load_tables()
    ce = [tables.ce_fcti[n] for n in range(1, 9)]
    assert all(v > 0 for v in ce)
    assert ce[0] < ce[3], "a 4-person household spends more than a single person"
    assert set(tables.meps_oop) == {"esi", "marketplace", "medicare_advantage"}
    assert all(v >= 0 for v in tables.meps_oop.values())
    assert (tables.child_care_county.index.str.len() == 5).all()
    assert (tables.ma_pd_county.index.str.len() == 5).all()
    assert (tables.ma_pd_county >= 0).all()
    national = tables.child_care_national
    assert national["study_year"] == 2022 and national["center_infant_weekly"] > 0
    # (I) never falls with size; the size 5 -> 6 margin is small, so a rebuild
    # could invert it.
    assert all(a <= b for a, b in zip(ce, ce[1:])), ce
    # Fallback coverage the docs describe: Indiana and New Mexico have no NDCP
    # prices and take the national median; every State row has center prices.
    assert not {"IN", "NM"} & set(tables.child_care_state.index)
    center = [c for c in tables.child_care_state.columns if c.startswith("center_")]
    assert tables.child_care_state[center].notna().all().all()
    # Mixed-year State medians (AK, MO) reflect CPI-U-normalized county prices
    # in the State's modal study year, not raw mixed-year nominal medians.
    assert float(tables.child_care_state.loc["AK", "center_infant_weekly"]) == pytest.approx(314.268, abs=0.05)
    assert float(tables.child_care_state.loc["MO", "center_infant_weekly"]) == pytest.approx(108.663, abs=0.05)
    # Alaska has no MA-PD plan with drug coverage in 2027 and gets $0.
    assert "AK" not in tables.ma_pd_state.index
    # Aggregate-only rule: committed CMS CSV carries no individual plan-segment ID.
    raw_ma = pd.read_csv(hr.get_tables.__globals__["DATA_DIR"] / "ma_pd_min_premium_by_county.csv", nrows=1)
    assert "min_plan_id" not in raw_ma.columns


REPLAYED = (
    "medicaid_income_level",
    "tax_unit_medicaid_income_level",
    "medicaid_optional_senior_or_disabled_income_limit",
    "va_medicaid_lifc_income_limit",
    "mo_mhf_parent_income_limit",
    "mo_chip_premium",
)


@pytest.mark.parametrize("name", REPLAYED)
def test_replayed_formulas_still_call_the_fpg_helper(name):
    # The swap is a silent no-op if a policyengine-us release stops calling
    # the module-level fpg() helper.
    formula = PATCHED[name][0].formula
    assert "fpg" in formula.__code__.co_names
    assert callable(formula.__globals__["fpg"])


def test_cpi_and_out_of_pocket_index_pinned():
    # Published values, independent of the code under test: BLS CPI-U annual
    # averages and the CMS out-of-pocket per-capita series as policyengine-us
    # stores them.
    params = CountryTaxBenefitSystem().parameters
    assert hr.cpi_u_annual(params, 2018) == pytest.approx(251.107, abs=0.01)
    assert hr.cpi_u_annual(params, 2021) == pytest.approx(270.970, abs=0.01)
    assert hr.cpi_u_annual(params, 2022) == pytest.approx(292.6, abs=0.1)
    assert hr.moop_index(params, 2024) == pytest.approx(1619, abs=1)
