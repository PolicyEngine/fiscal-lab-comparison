"""H.R. 1428 (Poverty Line Act of 2025) with each household's own poverty line.

New CSBG sec. 673(2)(C)(i) makes the line the sum of six components for a
household of a given size in a given county:

(I)   food, clothing, telephone and internet: 83 percent of the mean of the
      47th-53rd percentile band of Consumer Expenditure Survey spending,
      times the county "other basic goods factor" (clause (iv), at least 1.2);
(II)  the HUD Fair Market Rent for the bedroom count appropriate for the
      household size, times the same factor;
(III) for up to 6 members under 5, average child care prices (DOL NDCP);
(IV)  for up to 6 members enrolled in employer-sponsored coverage, median
      non-premium out-of-pocket costs (MEPS-HC);
(V)   for up to 6 members not on an employer plan and not eligible for
      Medicare (the reform's reading of the clause), a benchmark plan
      premium (the second-lowest silver premium stands in) plus median
      out-of-pocket costs;
(VI)  for up to 6 Medicare-eligible members, the lowest-cost Medicare
      Advantage plan with drug coverage plus median out-of-pocket costs.

Clause (ii) prices each member above 8 at the average incremental cost,
clause (vi) applies economies-of-scale multipliers, and (E)(ii) floors the
line at today's guideline adjusted for inflation.

The reform computes that line for the main program units PolicyEngine tests
against the guideline (SPM unit, tax unit, SNAP unit, Medicaid household, the
1- or 2-person units of the Medicare Savings Programs and the aged and
disabled Medicaid pathway) and replaces the guideline in the variables listed
in PATCHED from 2030. Choices the bill leaves to the Secretary are named
parameters under ``gov.contrib.hr1428_line``; docs/hr1428_household_line.md
states each default, and each reading of the text fixed in code, and why.
"""

from __future__ import annotations

import types
from functools import lru_cache

import numpy as np
import pandas as pd
from policyengine_core.parameters import ParameterNode
from policyengine_core.periods import Instant, Period
from policyengine_core.periods import period as make_period
from policyengine_us.model_api import (
    MONTH,
    MONTHS_IN_YEAR,
    USD,
    YEAR,
    MaritalUnit,
    Person,
    Reform,
    SPMUnit,
    TaxUnit,
    Variable,
    clip,
    max_,
    where,
)
from policyengine_us.parameters.gov.hud.fmr import (
    available_fmr_years,
    fair_market_rents,
    nearest_fmr_year,
)

from .tables import CHILD_CARE_PRICES, get_tables

FIRST_YEAR = 2030
SIZES = tuple(range(1, 9))
MEMBER_COMPONENTS = ("child_care", "esi", "non_esi", "medicare")
COMPONENTS = ("fcti", "housing", *MEMBER_COMPONENTS)
WEEKS_IN_YEAR = 52
# HUD's convention for units above 4 bedrooms: the 4-bedroom FMR plus 15
# percent per extra bedroom (policyengine_us hud_fair_market_rent.py uses it).
EXTRA_BEDROOM_FMR_INCREMENT = 0.15
# The bill's caps: "for up to 6 household members" in (III)-(VI).
MEMBER_CAP = 6
# Two persons per bedroom, at least one bedroom: an assumption, since HUD
# publishes no size-only bedroom standard (24 CFR 982.402 leaves it to PHAs).
DEFAULT_BEDROOMS = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3, 7: 4, 8: 4}
# 7 U.S.C. 2014(e)(1)(A): SNAP standard deduction of 8.31 percent of the
# poverty line for household sizes 1-6, subject to its floor.
SNAP_STD_DEDUCTION_SHARE = 0.0831
SNAP_STD_DEDUCTION_MAX_SIZE = 6


# ---------------------------------------------------------------------------
# Parameters added at runtime under gov.contrib.hr1428_line
# ---------------------------------------------------------------------------


def _const(value) -> dict:
    return {"values": {"0000-01-01": value}}


def parameter_data(
    first_year: int = FIRST_YEAR,
    other_basic_goods_factor: float = 1.2,
    bedrooms: dict[int, int] | None = None,
    economies_of_scale: dict[str, dict[int, float]] | None = None,
    member_cap: int = MEMBER_CAP,
    child_care_center_share: float = 1.0,
    esi_and_medicare_in_both: bool = True,
    include_part_b_premium: bool = False,
    floor_applies: bool = True,
    flat_factor: float = 0.0,
) -> dict:
    """The reform's parameter tree. Defaults are the documented central
    assumptions; any argument is a named sensitivity."""
    bedrooms = {**DEFAULT_BEDROOMS, **(bedrooms or {})}
    scale = {c: {n: 1.0 for n in SIZES} for c in COMPONENTS}
    for component, by_size in (economies_of_scale or {}).items():
        if component not in scale:
            raise ValueError(f"unknown component {component!r}")
        scale[component].update(by_size)
    return {
        "in_effect": {"values": {"0000-01-01": False, f"{first_year}-01-01": True}},
        "other_basic_goods_factor": _const(float(other_basic_goods_factor)),
        "bedrooms": {str(n): _const(int(bedrooms[n])) for n in SIZES},
        "economies_of_scale": {
            c: {str(n): _const(float(scale[c][n])) for n in SIZES} for c in COMPONENTS
        },
        "member_cap": _const(int(member_cap)),
        "child_care": {
            "center_share": _const(float(child_care_center_share)),
            "max_age": _const(5),
        },
        "health": {
            "esi_and_medicare_in_both": _const(bool(esi_and_medicare_in_both)),
            "include_part_b_premium": _const(bool(include_part_b_premium)),
        },
        "floor_applies": _const(bool(floor_applies)),
        # Diagnostic only: when positive, every line is flat_factor x today's
        # guideline, to measure which program paths the overrides reach.
        "flat_factor": _const(float(flat_factor)),
    }


# ---------------------------------------------------------------------------
# Price indices
# ---------------------------------------------------------------------------


def _year_of(when) -> int:
    if isinstance(when, Period):
        return when.start.year
    if isinstance(when, Instant):
        return when.year
    return int(str(when)[:4])


def _at(parameters, year: int):
    return parameters(f"{year}-01-01")


def cpi_u_annual(parameters, year: int) -> float:
    """CPI-U calendar-year average. From 2022 PolicyEngine stores it as
    gov.hhs.uprating (BLS annual averages, then CBO projections); earlier
    years average gov.bls.cpi.cpi_u's monthly values."""
    if year >= 2022:
        return float(_at(parameters, year).gov.hhs.uprating)
    months = [float(parameters(f"{year}-{m:02d}-01").gov.bls.cpi.cpi_u) for m in range(1, 13)]
    return float(np.mean(months))


def moop_index(parameters, year: int) -> float:
    """CMS national health expenditure out-of-pocket spending per person, the
    index PolicyEngine uprates medical expenses with."""
    return float(_at(parameters, year).calibration.gov.hhs.cms.moop_per_capita)


def _cpi_ratio(parameters, year: int, base_years) -> np.ndarray:
    base_years = np.asarray(base_years, dtype=int)
    out = np.ones(base_years.shape, dtype=float)
    target = cpi_u_annual(parameters, year)
    for base in np.unique(base_years):
        out[base_years == base] = target / cpi_u_annual(parameters, int(base))
    return out


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _fmr_tables() -> dict[int, tuple[pd.Index, np.ndarray]]:
    out = {}
    for fy in available_fmr_years:
        wide = (
            fair_market_rents[fair_market_rents["year"] == fy]
            .pivot(index="county_fips", columns="bedrooms", values="value")
            .reindex(columns=range(5))
        )
        out[fy] = (pd.Index(wide.index.astype(str)), wide.to_numpy(dtype=float))
    return out


def monthly_fmr(county_fips, bedrooms, year: int) -> tuple[np.ndarray, np.ndarray]:
    """Monthly FMR for each (county, bedroom count) and the HUD fiscal year
    it comes from. Follows policyengine_us's hud_fair_market_rent: the latest
    bundled fiscal year at or before ``year``, earlier bundled years for
    counties missing from it (Connecticut's legacy counties), 4-bedroom FMR
    plus 15 percent per bedroom above 4, and 0 for a county HUD does not list."""
    county = pd.Index(np.asarray(county_fips).astype(str)).str.zfill(5)
    beds = np.asarray(bedrooms).astype(int)
    col = np.clip(beds, 0, 4)
    out = np.full(len(county), np.nan)
    used = np.zeros(len(county), dtype=int)
    fy = nearest_fmr_year(year)
    tables = _fmr_tables()
    for y in sorted((c for c in available_fmr_years if c <= fy), reverse=True):
        index, values = tables[y]
        row = index.get_indexer(county)
        fill = (row >= 0) & np.isnan(out)
        out[fill] = values[row[fill], col[fill]]
        used[fill] = y
    used[used == 0] = fy
    out = np.nan_to_num(out) * (1 + EXTRA_BEDROOM_FMR_INCREMENT * np.maximum(beds - 4, 0))
    return out, used


def _lookup(table, keys) -> np.ndarray:
    """Values of a Series (or DataFrame rows) at ``keys``, NaN where absent."""
    index = table.index
    row = index.get_indexer(pd.Index(np.asarray(keys).astype(str)))
    values = table.to_numpy(dtype=float)
    out = np.full((len(row),) + values.shape[1:], np.nan)
    hit = row >= 0
    out[hit] = values[row[hit]]
    return out


def _county_then_state(county_table, state_table, county_fips, state_code) -> np.ndarray:
    county = pd.Index(np.asarray(county_fips).astype(str)).str.zfill(5)
    by_county = _lookup(county_table, county)
    by_state = _lookup(state_table, state_code)
    return np.where(np.isnan(by_county), by_state, by_county)


# ---------------------------------------------------------------------------
# The line
# ---------------------------------------------------------------------------


def _p(parameters, year: int):
    return _at(parameters, year).gov.contrib.hr1428_line


def in_effect(parameters, year: int) -> bool:
    return bool(_p(parameters, year).in_effect)


def _by_size(node) -> np.ndarray:
    return np.array([float(node[str(n)]) for n in SIZES])


def guideline(parameters, year: int, state_group, size) -> np.ndarray:
    """Today's guideline for ``size`` as PolicyEngine uprates it: the floor
    of new sec. 673(2)(E)(ii)."""
    fpg = _at(parameters, year).gov.hhs.fpg
    return fpg.first_person[state_group] + fpg.additional_person[state_group] * (
        np.asarray(size) - 1
    )


def size_part(parameters, year: int, county_fips, size) -> dict[str, np.ndarray]:
    """Clauses (I) and (II) for each unit, times the other basic goods factor
    and the economies-of-scale multipliers, in ``year`` dollars. Sizes above 8
    add clause (ii)'s average incremental cost, (S(8) - S(1)) / 7 per extra
    member."""
    t = get_tables()
    p = _p(parameters, year)
    factor = float(p.other_basic_goods_factor)
    bedrooms = _by_size(p.bedrooms).astype(int)
    scale_fcti = _by_size(p.economies_of_scale.fcti)
    scale_housing = _by_size(p.economies_of_scale.housing)
    ce = np.array([t.ce_fcti[n] for n in SIZES]) * (
        cpi_u_annual(parameters, year) / cpi_u_annual(parameters, t.ce_price_year)
    )
    county = np.asarray(county_fips).astype(str)
    n = np.maximum(np.round(np.asarray(size)).astype(int), 1)

    def at(k):
        i = k - 1
        fmr, fmr_year = monthly_fmr(county, bedrooms[i], year)
        housing = fmr * MONTHS_IN_YEAR * _cpi_ratio(parameters, year, fmr_year)
        return {
            "fcti": ce[i] * scale_fcti[i] * factor,
            "housing": housing * scale_housing[i] * factor,
        }

    parts = at(np.minimum(n, 8))
    over = n > 8
    if over.any():
        s8 = at(np.full_like(n, 8))
        s1 = at(np.ones_like(n))
        for key in parts:
            step = (s8[key] - s1[key]) / 7
            parts[key] = np.where(over, s8[key] + (n - 8) * step, parts[key])
    return parts


def line_components(parameters, year: int, county_fips, size, members) -> dict[str, np.ndarray]:
    """All six components for units of ``size``. ``members(component)``
    returns the unit's capped member totals for clauses (III)-(VI)."""
    p = _p(parameters, year)
    n = np.maximum(np.round(np.asarray(size)).astype(int), 1)
    i = np.minimum(n, 8) - 1
    out = size_part(parameters, year, county_fips, n)
    for component in MEMBER_COMPONENTS:
        scale = _by_size(p.economies_of_scale[component])[i]
        out[component] = np.asarray(members(component), dtype=float) * scale
    return out


def program_line(parameters, when, county_fips, state_group, size, members) -> np.ndarray:
    """The annual line for units of ``size`` in the year of ``when``: today's
    guideline before the reform takes effect, else the sum of the components,
    floored at today's guideline."""
    year = _year_of(when)
    floor = guideline(parameters, year, state_group, size)
    if not in_effect(parameters, year):
        return floor
    p = _p(parameters, year)
    if float(p.flat_factor) > 0:
        return float(p.flat_factor) * floor
    total = sum(line_components(parameters, year, county_fips, size, members).values())
    return np.where(bool(p.floor_applies), np.maximum(total, floor), total)


# ---------------------------------------------------------------------------
# Person-level member costs, clauses (III)-(VI)
# ---------------------------------------------------------------------------


class hr1428_child_care_member(Variable):
    value_type = bool
    entity = Person
    definition_period = YEAR
    label = "H.R. 1428: member under 5 priced for child care"

    def formula(person, period, parameters):
        p = parameters(period).gov.contrib.hr1428_line
        return person("age", period) < p.child_care.max_age


class hr1428_child_care_cost(Variable):
    value_type = float
    entity = Person
    definition_period = YEAR
    unit = USD
    label = "H.R. 1428: child care price for a member under 5"
    documentation = (
        "NDCP weekly full-time median for the county (the State median where "
        "the county has none, the national median where the State has none) "
        "for the member's age group (infant under 2, toddler 2, preschool "
        "3-4), times 52, from the price's study year to this year by CPI-U."
    )

    def formula(person, period, parameters):
        t = get_tables()
        p = parameters(period).gov.contrib.hr1428_line
        age = person("age", period)
        county = person.household("county_fips", period)
        state = person.household("state_code_str", period)
        columns = ["study_year", *CHILD_CARE_PRICES]
        prices = _county_then_state(
            t.child_care_county[columns], t.child_care_state[columns], county, state
        )
        # No county or State row at all (Indiana, New Mexico): national median.
        unpriced = np.isnan(prices[:, 0])
        prices[unpriced] = t.child_care_national[columns].to_numpy(dtype=float)
        col = {name: k for k, name in enumerate(columns)}
        group = np.where(age < 2, "infant", np.where(age < 3, "toddler", "preschool"))

        def price(setting):
            out = np.full(len(age), np.nan)
            for g in ("infant", "toddler", "preschool"):
                pick = group == g
                out[pick] = prices[pick, col[f"{setting}_{g}_weekly"]]
            return out

        center = price("center")
        home = price("home")
        share = float(p.child_care.center_share)
        weekly = share * center + (1 - share) * np.where(np.isnan(home), center, home)
        study_year = np.nan_to_num(prices[:, col["study_year"]], nan=period.start.year)
        annual = weekly * WEEKS_IN_YEAR * _cpi_ratio(parameters, period.start.year, study_year)
        member = person("hr1428_child_care_member", period)
        return where(member, np.nan_to_num(annual), 0)


class hr1428_medicare_member(Variable):
    value_type = bool
    entity = Person
    definition_period = YEAR
    label = "H.R. 1428: Medicare-eligible member (clause VI)"

    def formula(person, period, parameters):
        return person("is_medicare_eligible", period)


class hr1428_esi_member(Variable):
    value_type = bool
    entity = Person
    definition_period = YEAR
    label = "H.R. 1428: member enrolled in employer coverage (clause IV)"

    def formula(person, period, parameters):
        p = parameters(period).gov.contrib.hr1428_line.health
        medicare = person("hr1428_medicare_member", period)
        esi = person("has_esi", period)
        return esi & (p.esi_and_medicare_in_both | ~medicare)


class hr1428_non_esi_member(Variable):
    value_type = bool
    entity = Person
    definition_period = YEAR
    label = "H.R. 1428: member neither on employer coverage nor Medicare-eligible (clause V)"

    def formula(person, period, parameters):
        medicare = person("hr1428_medicare_member", period)
        return ~person("has_esi", period) & ~medicare


def _meps(parameters, year: int, category: str) -> float:
    t = get_tables()
    ratio = moop_index(parameters, year) / moop_index(parameters, t.meps_price_year)
    return t.meps_oop[category] * ratio


class hr1428_esi_cost(Variable):
    value_type = float
    entity = Person
    definition_period = YEAR
    unit = USD
    label = "H.R. 1428: clause (IV) cost for a member on employer coverage"

    def formula(person, period, parameters):
        member = person("hr1428_esi_member", period)
        return where(member, _meps(parameters, period.start.year, "esi"), 0)


class hr1428_benchmark_premium(Variable):
    value_type = float
    entity = Person
    definition_period = YEAR
    unit = USD
    label = "H.R. 1428: benchmark plan premium for the member's age and rating area"
    documentation = (
        "Annual second-lowest-cost silver premium for this member alone: "
        "slcsp_age_0 for the household's rating area times the state's age "
        "curve. Neither input depends on the poverty guideline, unlike slcsp, "
        "which counts only members who pay an ACA premium."
    )

    def formula(person, period, parameters):
        month = period.first_month
        base = person.household("slcsp_age_0", month)
        curve = person("slcsp_age_curve_multiplier", month)
        return base * curve * MONTHS_IN_YEAR


class hr1428_non_esi_cost(Variable):
    value_type = float
    entity = Person
    definition_period = YEAR
    unit = USD
    label = "H.R. 1428: clause (V) cost for a member without employer coverage or Medicare"

    def formula(person, period, parameters):
        member = person("hr1428_non_esi_member", period)
        premium = person("hr1428_benchmark_premium", period)
        return where(member, premium + _meps(parameters, period.start.year, "marketplace"), 0)


class hr1428_medicare_cost(Variable):
    value_type = float
    entity = Person
    definition_period = YEAR
    unit = USD
    label = "H.R. 1428: clause (VI) cost for a Medicare-eligible member"
    documentation = (
        "Lowest monthly premium of a Medicare Advantage plan with drug "
        "coverage in the county (state median of county minimums where the "
        "county has none) times 12, from the plan year by CPI-U, plus the "
        "MEPS median out-of-pocket cost of Medicare Advantage enrollees. The "
        "Part B premium is excluded unless health.include_part_b_premium."
    )

    def formula(person, period, parameters):
        t = get_tables()
        p = parameters(period).gov.contrib.hr1428_line.health
        year = period.start.year
        county = person.household("county_fips", period)
        state = person.household("state_code_str", period)
        monthly = _county_then_state(t.ma_pd_county, t.ma_pd_state, county, state)
        premium = np.nan_to_num(monthly) * MONTHS_IN_YEAR * (
            cpi_u_annual(parameters, year) / cpi_u_annual(parameters, t.ma_pd_plan_year)
        )
        # PolicyEngine stores the Part B premium through 2026 without uprating.
        part_b_year = min(year, 2026)
        part_b = person("base_part_b_premium", period) * (
            moop_index(parameters, year) / moop_index(parameters, part_b_year)
        )
        cost = premium + where(p.include_part_b_premium, part_b, 0)
        cost = cost + _meps(parameters, year, "medicare_advantage")
        return where(person("hr1428_medicare_member", period), cost, 0)


# Unit totals of each member component, capped at MEMBER_CAP members: a unit
# with more qualifying members than the cap gets cap x their average cost.
def _member_total_variable(entity, component: str):
    def formula(unit, period, parameters):
        cap = parameters(period).gov.contrib.hr1428_line.member_cap
        cost = unit.sum(unit.members(f"hr1428_{component}_cost", period))
        count = unit.sum(unit.members(f"hr1428_{component}_member", period))
        return where(count > cap, cost * cap / max_(count, 1), cost)

    name = f"hr1428_{entity.key}_{component}_total"
    return type(
        name,
        (Variable,),
        {
            "value_type": float,
            "entity": entity,
            "definition_period": YEAR,
            "unit": USD,
            "label": f"H.R. 1428: {component} cost of the {entity.key}'s members, capped",
            "formula": formula,
            "__module__": __name__,
        },
    )


MEMBER_TOTALS = {
    (entity.key, component): _member_total_variable(entity, component)
    for entity in (SPMUnit, TaxUnit, MaritalUnit)
    for component in MEMBER_COMPONENTS
}


def _members_of(population, entity_key: str, when):
    """members(component) for a unit population or, through its projector,
    for persons (e.g. person.tax_unit)."""
    year_period = make_period(str(_year_of(when)))

    def members(component):
        return population(f"hr1428_{entity_key}_{component}_total", year_period)

    return members


# Diagnostic decomposition of the SPM unit's line.
def _spm_component_variable(component: str):
    def formula(spm_unit, period, parameters):
        year = period.start.year
        if not in_effect(parameters, year):
            return np.zeros(spm_unit.count)
        parts = line_components(
            parameters,
            year,
            spm_unit.household("county_fips", period),
            spm_unit("spm_unit_size", period),
            _members_of(spm_unit, "spm_unit", period),
        )
        return parts[component]

    name = f"hr1428_spm_unit_{component}"
    return type(
        name,
        (Variable,),
        {
            "value_type": float,
            "entity": SPMUnit,
            "definition_period": YEAR,
            "unit": USD,
            "label": f"H.R. 1428: {component} component of the SPM unit's line",
            "formula": formula,
            "__module__": __name__,
        },
    )


SPM_COMPONENTS = {c: _spm_component_variable(c) for c in COMPONENTS}


class hr1428_spm_unit_guideline(Variable):
    value_type = float
    entity = SPMUnit
    definition_period = YEAR
    unit = USD
    label = "Today's guideline for the SPM unit (the H.R. 1428 floor)"

    def formula(spm_unit, period, parameters):
        return guideline(
            parameters,
            period.start.year,
            spm_unit.household("state_group_str", period),
            spm_unit("spm_unit_size", period),
        )


# ---------------------------------------------------------------------------
# Overrides of PolicyEngine's guideline readers
# ---------------------------------------------------------------------------

from policyengine_us.variables.gov.hhs.medicaid.eligibility.categories.medicaid_optional_senior_or_disabled_income_limit import (  # noqa: E402
    medicaid_optional_senior_or_disabled_income_limit as _base_senior_limit,
)
from policyengine_us.variables.gov.hhs.medicaid.income.medicaid_income_level import (  # noqa: E402
    medicaid_income_level as _base_medicaid_income_level,
)
from policyengine_us.variables.gov.hhs.medicaid.income.tax_unit_medicaid_income_level import (  # noqa: E402
    tax_unit_medicaid_income_level as _base_tax_unit_medicaid_income_level,
)
from policyengine_us.variables.gov.hhs.medicare.savings_programs.income.msp_fpg import (  # noqa: E402
    msp_fpg as _base_msp_fpg,
)
from policyengine_us.variables.gov.hhs.spm_unit_fpg import spm_unit_fpg as _base_spm_unit_fpg  # noqa: E402
from policyengine_us.variables.gov.hhs.tanf.non_cash.tanf_non_cash_fpg import (  # noqa: E402
    tanf_non_cash_fpg as _base_tanf_non_cash_fpg,
)
from policyengine_us.variables.gov.hhs.tanf.tanf_fpg import tanf_fpg as _base_tanf_fpg  # noqa: E402
from policyengine_us.variables.gov.hhs.tax_unit_fpg import tax_unit_fpg as _base_tax_unit_fpg  # noqa: E402
from policyengine_us.variables.gov.states.mo.dss.mhf.mo_mhf_parent_income_limit import (  # noqa: E402
    mo_mhf_parent_income_limit as _base_mo_mhf_parent_income_limit,
)
from policyengine_us.variables.gov.states.mo.hhs.chip.mo_chip_premium import (  # noqa: E402
    mo_chip_premium as _base_mo_chip_premium,
)
from policyengine_us.variables.gov.states.va.dmas.medicaid.lifc.va_medicaid_lifc_income_limit import (  # noqa: E402
    va_medicaid_lifc_income_limit as _base_va_lifc_limit,
)
from policyengine_us.variables.gov.usda.snap.income.deductions.snap_standard_deduction import (  # noqa: E402
    snap_standard_deduction as _base_snap_standard_deduction,
)
from policyengine_us.variables.gov.usda.snap.income.snap_fpg import snap_fpg as _base_snap_fpg  # noqa: E402
from policyengine_us.variables.gov.usda.wic.wic_income_limit import (  # noqa: E402
    wic_income_limit as _base_wic_income_limit,
)


def _override(base, formula, documentation: str):
    """A Variable with ``base``'s name and metadata and a new formula."""
    attrs = {
        key: getattr(base, key)
        for key in ("value_type", "entity", "definition_period", "unit", "label", "reference", "defined_for")
        if hasattr(base, key) and getattr(base, key) is not None
    }
    attrs.update(
        formula=formula,
        documentation=f"{documentation} (H.R. 1428 household line from {FIRST_YEAR}.)",
        __module__=__name__,
    )
    return type(base.__name__, (Variable,), attrs)


def _replay_with_line(base, members_for):
    """``base``'s own formula with its imported fpg(size, state_group, when,
    parameters) helper swapped for the household line. ``members_for(entity,
    when)`` gives the member totals of the unit the line belongs to."""

    def formula(entity, period, parameters):
        county = entity.household("county_fips", period)

        def line_fpg(unit_size, state_group, when, params):
            return program_line(
                params, when, county, state_group, unit_size, members_for(entity, when)
            )

        source = base.formula
        swapped = types.FunctionType(
            source.__code__, {**source.__globals__, "fpg": line_fpg}, source.__name__
        )
        return swapped(entity, period, parameters)

    return formula


def _snap_unit_members(spm_unit, period, parameters, when):
    """Member totals over the SNAP unit: the SPM unit's members less those
    ``is_snap_excluded_member`` drops in ``period``, the members
    ``snap_unit_size`` counts. Costs are priced in the year of ``when``."""
    year_period = make_period(str(_year_of(when)))
    cap = parameters(year_period).gov.contrib.hr1428_line.member_cap
    included = ~spm_unit.members("is_snap_excluded_member", period)

    def members(component):
        cost = spm_unit.sum(spm_unit.members(f"hr1428_{component}_cost", year_period) * included)
        count = spm_unit.sum(spm_unit.members(f"hr1428_{component}_member", year_period) * included)
        return where(count > cap, cost * cap / max_(count, 1), cost)

    return members


def _snap_year(period) -> int:
    """The calendar year whose guideline SNAP and TANF read: October 1 rule."""
    return period.start.year if period.start.month >= 10 else period.start.year - 1


def _spm_unit_fpg(spm_unit, period, parameters):
    if not in_effect(parameters, period.start.year):
        return _base_spm_unit_fpg.formula(spm_unit, period, parameters)
    return program_line(
        parameters,
        period,
        spm_unit.household("county_fips", period),
        spm_unit.household("state_group_str", period),
        spm_unit("spm_unit_size", period),
        _members_of(spm_unit, "spm_unit", period),
    )


def _tax_unit_fpg(tax_unit, period, parameters):
    if not in_effect(parameters, period.start.year):
        return _base_tax_unit_fpg.formula(tax_unit, period, parameters)
    return program_line(
        parameters,
        period,
        tax_unit.household("county_fips", period),
        tax_unit.household("state_group_str", period),
        tax_unit("tax_unit_size", period),
        _members_of(tax_unit, "tax_unit", period),
    )


def _snap_line_monthly(spm_unit, period, parameters, size, members) -> np.ndarray:
    year = _snap_year(period)
    return (
        program_line(
            parameters,
            year,
            spm_unit.household("county_fips", period.this_year),
            spm_unit.household("state_group_str", period.this_year),
            size,
            members(year),
        )
        / MONTHS_IN_YEAR
    )


def _snap_unit_line_monthly(spm_unit, period, parameters, size) -> np.ndarray:
    return _snap_line_monthly(
        spm_unit,
        period,
        parameters,
        size,
        lambda year: _snap_unit_members(spm_unit, period, parameters, year),
    )


def _snap_fpg(spm_unit, period, parameters):
    if not in_effect(parameters, _snap_year(period)):
        return _base_snap_fpg.formula(spm_unit, period, parameters)
    return _snap_unit_line_monthly(spm_unit, period, parameters, spm_unit("snap_unit_size", period))


def _snap_standard_deduction(spm_unit, period, parameters):
    base = _base_snap_standard_deduction.formula(spm_unit, period, parameters)
    if not in_effect(parameters, _snap_year(period)):
        return base
    size = clip(spm_unit("snap_unit_size", period), 1, SNAP_STD_DEDUCTION_MAX_SIZE)
    line = _snap_unit_line_monthly(spm_unit, period, parameters, size)
    return max_(base, SNAP_STD_DEDUCTION_SHARE * line)


def _tanf_fpg(spm_unit, period, parameters):
    if not in_effect(parameters, _snap_year(period)):
        return _base_tanf_fpg.formula(spm_unit, period, parameters)
    return _snap_line_monthly(
        spm_unit,
        period,
        parameters,
        spm_unit("spm_unit_size", period.this_year),
        lambda year: _members_of(spm_unit, "spm_unit", year),
    )


def _tanf_non_cash_fpg(spm_unit, period, parameters):
    state = spm_unit.household("state_code_str", period.this_year)
    start_month = parameters(period).gov.hhs.tanf.non_cash.income_limit.fpg_year_start_month[state]
    year = period.start.year
    if not (in_effect(parameters, year) or in_effect(parameters, year - 1)):
        return _base_tanf_non_cash_fpg.formula(spm_unit, period, parameters)
    size = spm_unit("snap_unit_size", period)
    county = spm_unit.household("county_fips", period.this_year)
    state_group = spm_unit.household("state_group_str", period.this_year)

    def monthly(guideline_year):
        return (
            program_line(
                parameters,
                guideline_year,
                county,
                state_group,
                size,
                _snap_unit_members(spm_unit, period, parameters, guideline_year),
            )
            / MONTHS_IN_YEAR
        )

    return where(period.start.month >= start_month, monthly(year), monthly(year - 1))


def _msp_fpg(person, period, parameters):
    if not in_effect(parameters, period.start.year):
        return _base_msp_fpg.formula(person, period, parameters)
    married = person.spm_unit("spm_unit_is_married", period.this_year)
    return program_line(
        parameters,
        period,
        person.household("county_fips", period),
        person.household("state_group_str", period),
        where(married, 2, 1),
        _members_of(person.marital_unit, "marital_unit", period),
    )


def _wic_income_limit(spm_unit, period, parameters):
    year = period.start.year
    guideline_year = year if period.start.month >= 7 else year - 1
    if not in_effect(parameters, guideline_year):
        return _base_wic_income_limit.formula(spm_unit, period, parameters)
    this_year = period.this_year
    size = spm_unit("spm_unit_size", this_year) + spm_unit.sum(
        spm_unit.members("current_pregnancies", this_year)
    )
    state_group = spm_unit.household("state_group_str", this_year)
    wic_state_group = np.where(np.isin(state_group, ("AK", "HI")), state_group, "CONTIGUOUS_US")
    line = program_line(
        parameters,
        guideline_year,
        spm_unit.household("county_fips", this_year),
        wic_state_group,
        size,
        _members_of(spm_unit, "spm_unit", guideline_year),
    )
    reduced = parameters(period).gov.usda.school_meals.income.limit.REDUCED
    return np.ceil(line * reduced)


def _tax_unit_members(entity, when):
    """Member totals of the tax unit: the tax unit itself, or a person's."""
    population = entity.tax_unit if entity.entity.key == "person" else entity
    return _members_of(population, "tax_unit", when)


def _marital_unit_members(person, when):
    return _members_of(person.marital_unit, "marital_unit", when)


PATCHED = {
    # name: (base class, new formula, what it does)
    "spm_unit_fpg": (_base_spm_unit_fpg, _spm_unit_fpg, "SPM unit's line at its size"),
    "tax_unit_fpg": (_base_tax_unit_fpg, _tax_unit_fpg, "Tax unit's line at its size"),
    "snap_fpg": (_base_snap_fpg, _snap_fpg, "SNAP unit's line, October 1 vintage"),
    "snap_standard_deduction": (
        _base_snap_standard_deduction,
        _snap_standard_deduction,
        "Larger of today's deduction and 8.31 percent of the unit's own line (sizes 1-6)",
    ),
    "tanf_fpg": (_base_tanf_fpg, _tanf_fpg, "SPM unit's line, October 1 vintage"),
    "tanf_non_cash_fpg": (
        _base_tanf_non_cash_fpg,
        _tanf_non_cash_fpg,
        "SNAP unit's line at each state's BBCE cutover month",
    ),
    "msp_fpg": (_base_msp_fpg, _msp_fpg, "Line for the person alone or the married couple"),
    "medicaid_income_level": (
        _base_medicaid_income_level,
        _replay_with_line(_base_medicaid_income_level, _tax_unit_members),
        "Medicaid/CHIP income over the line at the MAGI household size",
    ),
    "tax_unit_medicaid_income_level": (
        _base_tax_unit_medicaid_income_level,
        _replay_with_line(_base_tax_unit_medicaid_income_level, _tax_unit_members),
        "Tax unit MAGI over the line at its size plus pregnancies",
    ),
    "medicaid_optional_senior_or_disabled_income_limit": (
        _base_senior_limit,
        _replay_with_line(_base_senior_limit, _marital_unit_members),
        "Aged and disabled pathway: line for the person or couple",
    ),
    "va_medicaid_lifc_income_limit": (
        _base_va_lifc_limit,
        _replay_with_line(_base_va_lifc_limit, _tax_unit_members),
        "Virginia's dollar limit over the same line as medicaid_income_level",
    ),
    "mo_mhf_parent_income_limit": (
        _base_mo_mhf_parent_income_limit,
        _replay_with_line(_base_mo_mhf_parent_income_limit, _tax_unit_members),
        "Missouri's dollar limit over the same line as medicaid_income_level",
    ),
    "mo_chip_premium": (
        _base_mo_chip_premium,
        _replay_with_line(_base_mo_chip_premium, _tax_unit_members),
        "Missouri CHIP premium tiers on the tax unit's line",
    ),
    "wic_income_limit": (
        _base_wic_income_limit,
        _wic_income_limit,
        "185 percent of the SPM unit's line at its size plus pregnancies, July 1 vintage",
    ),
}


def _variables_to_add():
    return [
        hr1428_child_care_member,
        hr1428_child_care_cost,
        hr1428_medicare_member,
        hr1428_esi_member,
        hr1428_non_esi_member,
        hr1428_esi_cost,
        hr1428_benchmark_premium,
        hr1428_non_esi_cost,
        hr1428_medicare_cost,
        hr1428_spm_unit_guideline,
        *MEMBER_TOTALS.values(),
        *SPM_COMPONENTS.values(),
    ]


def _overrides():
    return [_override(base, formula, doc) for base, formula, doc in PATCHED.values()]


def hr1428_household_line_reform(**assumptions) -> type[Reform]:
    """A Reform class for policyengine_us.Microsimulation(reform=...).
    Keyword arguments go to ``parameter_data`` (named sensitivities)."""
    data = parameter_data(**assumptions)

    def add_parameters(parameters):
        contrib = parameters.gov.contrib
        # Reform.apply runs more than once per tax-benefit system.
        if "hr1428_line" not in contrib.children:
            contrib.add_child(
                "hr1428_line", ParameterNode("gov.contrib.hr1428_line", data=data)
            )
        return parameters

    additions = _variables_to_add()
    overrides = _overrides()

    class hr1428_household_line(Reform):
        def apply(self):
            self.modify_parameters(add_parameters)
            # update_variable also adds a new name, and unlike add_variable it
            # tolerates apply() running again on the same system.
            for variable in (*additions, *overrides):
                self.update_variable(variable)

    hr1428_household_line.assumptions = dict(assumptions)
    return hr1428_household_line
