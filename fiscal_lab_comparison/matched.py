"""PolicyEngine US reforms and single-run hook for the matched H.R. 1428 arms."""

import gc
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from functools import cache
from hashlib import sha256
from threading import Lock, get_ident
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
from policyengine_us.model_api import (
    MONTH,
    MONTHS_IN_YEAR,
    YEAR,
    Person,
    Reform,
    Variable,
)
from policyengine_us.system import system as current_law
from policyengine_us.variables.gov.hhs.medicaid.eligibility.categories.medicaid_optional_senior_or_disabled_income_limit import (
    medicaid_optional_senior_or_disabled_income_limit as BaseSeniorLimit,
)
from policyengine_us.variables.gov.hhs.medicare.savings_programs.category.msp_category import (
    MSPCategory,
)
from policyengine_us.variables.gov.hhs.medicare.savings_programs.category.msp_category import (
    msp_category as BaseMSPCategory,
)
from policyengine_us.variables.gov.hhs.medicare.savings_programs.income.msp_fpg import (
    msp_fpg as BaseMSPFPG,
)
from policyengine_us.variables.gov.hhs.medicare.savings_programs.msp_part_a_premium_coverage import (
    msp_part_a_premium_coverage as BasePartA,
)
from policyengine_us.variables.gov.hhs.medicare.savings_programs.msp_part_b_premium_coverage import (
    msp_part_b_premium_coverage as BasePartB,
)
from policyengine_us.variables.gov.hhs.tax_unit_fpg import fpg

from .reforms import (
    FPG_FACTOR,
    FPG_REGIONS,
    HR1428_FPG_FIRST_YEAR,
    SNAP_TERRITORY_MULTIPLE,
    _baseline_parameters,
    hr1428_poverty_line,
)
from .senior_benefits import SOCIAL_SECURITY_BENEFITS, _check_benefits

if TYPE_CHECKING:
    from policyengine_us import Microsimulation

DENOMINATOR = "medicaid_slcsp_state_denominator"
COUPLE_LINE_FACTOR = 1.63
SENIOR_LIMIT_SHARE = 1.20
MSP_PARTICIPATION_RATE = 0.55
# The certified year file supplies these even though the model computes them.
STORED_FORMULA_INPUTS = frozenset(
    {
        "person_id",
        "person_weight",
        "marital_unit_weight",
        "spm_unit_weight",
        "tax_unit_weight",
        "weeks_worked",
        "has_marketplace_health_coverage",
        "is_spm_independent_minor_role",
    }
)


class medicaid_optional_senior_or_disabled_income_limit(Variable):
    def formula_2030(person, period, parameters):
        base_limit = BaseSeniorLimit.formula(person, period, parameters)
        unit_size = np.where(person.marital_unit.nb_persons() == 2, 2, 1)
        state_group = person.household("state_group_str", period)
        senior_limit = SENIOR_LIMIT_SHARE * fpg(
            unit_size, state_group, period, parameters
        )
        return np.where(person("age", period) >= 65, senior_limit, base_limit)


class msp_fpg(Variable):
    def formula_2030(person, period, parameters):
        base_line = BaseMSPFPG.formula(person, period, parameters)
        married = person.spm_unit("spm_unit_is_married", period.this_year)
        return base_line * np.where(married, COUPLE_LINE_FACTOR / FPG_FACTOR, 1)


class msp_direct_test(Variable):
    value_type = bool
    entity = Person
    definition_period = MONTH
    label = "MSP test of Medicare eligibility, income and assets"

    def formula_2030(person, period, parameters):
        return (
            person("is_medicare_eligible", period.this_year)
            & person("msp_income_eligible", period)
            & person("msp_asset_eligible", period)
        )


class msp_direct_test_in_b(Variable):
    value_type = bool
    entity = Person
    definition_period = MONTH
    label = "MSP direct test in the matched baseline"


class msp_draw(Variable):
    value_type = float
    entity = Person
    definition_period = YEAR
    label = "Seeded MSP participation draw"


class msp_entrant_declines(Variable):
    value_type = bool
    entity = Person
    definition_period = MONTH
    label = "New MSP entrant who declines coverage"

    def formula_2030(person, period, parameters):
        # Medicaid eligibility can depend on premiums via spenddown. Keep
        # this mask independent of Medicaid, category and premium amounts.
        return (
            person("msp_direct_test", period)
            & ~person("msp_direct_test_in_b", period)
            & (person("msp_draw", period.this_year) >= MSP_PARTICIPATION_RATE)
        )


class msp_category(Variable):
    def formula_2030(person, period, parameters):
        category = BaseMSPCategory.formula(person, period, parameters)
        return np.where(
            person("msp_entrant_declines", period), MSPCategory.NONE, category
        )


class msp_part_a_premium_coverage(Variable):
    def formula_2030(person, period, parameters):
        # Keep the bundle's QMB gate, which is independent of Medicaid.
        enrolled = person("medicare_enrolled", period)
        monthly_premium = person("base_part_a_premium", period) / MONTHS_IN_YEAR
        coverage = 0
        for month in period.get_subperiods(MONTH):
            covered = (
                enrolled
                & person("is_qmb_eligible", month)
                & ~person("msp_entrant_declines", month)
            )
            coverage += np.where(covered, monthly_premium, 0)
        return coverage


class msp_part_b_premium_coverage(Variable):
    def formula_2030(person, period, parameters):
        enrolled = person("medicare_enrolled", period)
        monthly_premium = person("base_part_b_premium", period) / MONTHS_IN_YEAR
        coverage = 0
        for month in period.get_subperiods(MONTH):
            covered = (
                enrolled
                & person("msp_income_eligible", month)
                & person("msp_asset_eligible", month)
                & ~person("msp_entrant_declines", month)
            )
            coverage += np.where(covered, monthly_premium, 0)
        return coverage


# The US constructor can apply each reform twice safely. Where a rule
# extends a bundle formula, it calls that formula directly from its module
# instead of looking up the variable already registered on the system.
class _SeniorRule(Reform):
    def apply(self):
        self.update_variable(msp_direct_test)
        self.update_variable(medicaid_optional_senior_or_disabled_income_limit)


class _CoupleLine(Reform):
    def apply(self):
        # Dividing by FPG_FACTOR in msp_fpg requires the 1.97 poverty-line reform.
        self.update_variable(msp_fpg)


class _Participation(Reform):
    def apply(self):
        self.update_variable(msp_direct_test_in_b)
        self.update_variable(msp_draw)
        self.update_variable(msp_entrant_declines)
        self.update_variable(msp_category)
        self.update_variable(msp_part_a_premium_coverage)
        self.update_variable(msp_part_b_premium_coverage)


@cache
def _poverty_line():
    return hr1428_poverty_line(FPG_FACTOR)


def arm_reform(arm: str) -> tuple | dict | None:
    """Return the US constructor's reform argument. R also needs B and draws."""
    if arm == "P":
        return None
    if arm == "B":
        return (_SeniorRule,)
    if arm not in ("N", "R100", "R"):
        raise ValueError(f"Unknown H.R. 1428 arm: {arm!r}")
    # A caller editing the reform must not change the values we check against.
    poverty_line = deepcopy(_poverty_line())
    if arm == "N":
        return poverty_line
    matched = (poverty_line, _SeniorRule, _CoupleLine)
    return matched if arm == "R100" else (*matched, _Participation)


def _month_starts(year):
    return tuple(f"{year}-{month:02d}-01" for month in range(1, 13))


@cache
def _plain_values(year):
    """Keep only scalar checks from a tree independent of the run's system."""
    parameters = _baseline_parameters()
    fpg = parameters.gov.hhs.fpg
    standard = parameters.gov.usda.snap.income.deductions.standard
    # Arizona and Montana TANF use fixed years. Premium tax credits look back
    # one year, and SNAP and state TANF switch guidelines in different months.
    guideline_dates = (
        "1992-01-01",
        "2023-01-01",
        *_month_starts(year - 1),
        *_month_starts(year),
    )
    guidelines = {
        (instant, kind, region): float(fpg.children[kind].children[region](instant))
        for instant in guideline_dates
        for kind in ("first_person", "additional_person")
        for region in FPG_REGIONS
    }
    deductions = {
        (instant, region, size): float(standard.children[region].children[size](instant))
        for instant in _month_starts(year)
        for region in (*FPG_REGIONS, *SNAP_TERRITORY_MULTIPLE)
        for size in map(str, range(1, 7))
    }
    return guidelines, deductions


def _check_snap_deductions(system, arm, deductions, reform):
    standard = system.parameters.gov.usda.snap.income.deductions.standard
    for (instant, region, size), plain in deductions.items():
        path = f"gov.usda.snap.income.deductions.standard.{region}.{size}"
        expected = plain
        for span, amount in reform.get(path, {}).items():
            start, stop = span.split(".")
            if start <= instant <= stop:
                expected = amount
                break
        value = standard.children[region].children[size](instant)
        if value != expected:
            raise ValueError(f"{arm} {instant} {path} is {value}, expected {expected}")


def _check_arm(system, arm, year):
    """Verify the run's parameters and active formulas without calculating."""
    raised_line = arm in ("N", "R100", "R")
    try:
        reform = _poverty_line() if raised_line else {}
        guidelines, deductions = _plain_values(year)
    finally:
        # Both the reform and the checks can populate this one-entry cache.
        if _baseline_parameters.cache_info().currsize:
            _baseline_parameters.cache_clear()
            gc.collect()  # Parent links keep the tree alive until collection.

    fpg = system.parameters.gov.hhs.fpg
    for (instant, kind, region), plain in guidelines.items():
        raised = raised_line and instant >= f"{HR1428_FPG_FIRST_YEAR}-01-01"
        expected = FPG_FACTOR * plain if raised else plain
        value = fpg.children[kind].children[region](instant)
        if value != expected:
            raise ValueError(
                f"{arm} {instant} fpg.{kind}.{region} is {value}, expected {expected}"
            )

    _check_snap_deductions(system, arm, deductions, reform)

    months = _month_starts(year)

    def check_formula(name, expected):
        variable = system.variables.get(name)
        if (
            variable is None
            or (expected is None and variable.formulas)
            or any(variable.get_formula(instant) is not expected for instant in months)
        ):
            raise ValueError(f"{arm} {year} has the wrong formula for {name}")
        abolition = system.parameters.gov.abolitions.children.get(name)
        if variable.is_neutralized or (
            abolition is not None and any(abolition(instant) for instant in months)
        ):
            raise ValueError(f"{arm} {year} has a neutralized variable {name}")

    senior = arm in ("B", "R100", "R")
    participation = arm == "R"
    for rule, base, enabled in (
        (medicaid_optional_senior_or_disabled_income_limit, BaseSeniorLimit, senior),
        (msp_fpg, BaseMSPFPG, arm in ("R100", "R")),
        (msp_category, BaseMSPCategory, participation),
        (msp_part_a_premium_coverage, BasePartA, participation),
        (msp_part_b_premium_coverage, BasePartB, participation),
    ):
        # A new dated rule would silently bypass the plain formula we wrap.
        name = rule.__name__
        plain = current_law.variables.get(name)
        # Core imports its own copy of each class. Check identity within that
        # copy and compare its code with the function imported by the arm.
        registered = getattr(type(plain), "formula", None)
        if (
            registered is None
            or len(plain.formulas) != 1
            or plain.get_formula() is not registered
            or registered.__code__ != base.formula.__code__
        ):
            raise ValueError(f"Unexpected plain law formula for {name}")
        check_formula(name, rule.formula_2030 if enabled else registered)

    for rule, enabled, formula in (
        (msp_direct_test, senior, msp_direct_test.formula_2030),
        (msp_entrant_declines, participation, msp_entrant_declines.formula_2030),
        (msp_direct_test_in_b, participation, None),
        (msp_draw, participation, None),
    ):
        name = rule.__name__
        if enabled:
            check_formula(name, formula)
        elif name in system.variables:
            raise ValueError(f"{arm} {year} has an unexpected variable {name}")


def person_draw(seed: int, person_id: int | str) -> float:
    """Hash a stable ID, independent of sample, row order, month and year."""
    if isinstance(person_id, (float, np.floating)) and person_id.is_integer():
        person_id = int(person_id)
    digest = sha256(f"{seed}:{person_id}".encode()).digest()
    # Use 24 bits so even the largest draw stays below 1 in a float32 holder.
    return int.from_bytes(digest[:3], "big") / 2**24


@dataclass(frozen=True)
class Pricing:
    """P's person-indexed Medicaid denominators for one calendar year."""

    year: int
    denominator: pd.Series


@dataclass(frozen=True, eq=False)
class SeniorInputs:
    """Adjust Social Security and file-reported Medicare for one run year."""

    year: int
    benefits: pd.DataFrame
    survey_medicare: bool

    def __post_init__(self):
        if not isinstance(self.year, int) or isinstance(self.year, bool):
            raise TypeError("year must be an int")
        if not isinstance(self.survey_medicare, bool):
            raise TypeError("survey_medicare must be a bool")
        _check_benefits(self.benefits)
        object.__setattr__(self, "benefits", self.benefits.copy())


@dataclass
class ArmRun:
    """The country simulation, available once the managed builder returns."""

    simulation: "Microsimulation | None" = None


def _align(values, ids, source):
    if (
        values.index.hasnans
        or not values.index.is_unique
        or len(values) != len(ids)
        or not ids.isin(values.index).all()
    ):
        raise ValueError(f"{source} person IDs must exactly match the run")
    return values.reindex(ids)


def _person_inputs(ids, year, pricing, direct_in_b, seed):
    """Validate all upstream inputs before setting any on the run."""
    if ids.hasnans or not ids.is_unique:
        raise ValueError("Run needs unique, nonmissing person IDs")
    if pricing.year != year:
        raise ValueError("P year differs from run year")
    denominator = _align(pricing.denominator, ids, "P").to_numpy(dtype=np.float32)
    if not np.isfinite(denominator).all() or (denominator < 0).any():
        raise ValueError("Missing or invalid P denominator")
    inputs = {(DENOMINATOR, year): denominator}
    if direct_in_b is None:
        return inputs

    tests = _align(direct_in_b, ids, "B")
    months = [f"{year}-{m:02d}" for m in range(1, 13)]
    if not tests.columns.is_unique or set(tests.columns) != set(months):
        raise ValueError("B must supply exactly twelve months for the run year")
    if tests.isna().any().any() or not all(
        pd.api.types.is_bool_dtype(dtype) for dtype in tests.dtypes
    ):
        raise ValueError("B tests must be complete boolean inputs")
    for month in months:
        inputs["msp_direct_test_in_b", month] = tests[month].to_numpy(bool)
    inputs["msp_draw", year] = np.fromiter(
        (person_draw(seed, i) for i in ids), dtype=np.float32, count=len(ids)
    )
    return inputs


def _senior_inputs(sim, year, options):
    """Read only stored inputs and build new arrays in simulation order."""
    if options.year != year:
        raise ValueError("Senior inputs year differs from run year")
    ids = pd.Index(sim.populations["person"].ids)
    if ids.hasnans or not ids.is_unique:
        raise ValueError("Run needs unique, nonmissing person IDs")

    def required_input(name):
        values = sim.get_array(name, year) if name in sim.input_variables else None
        if values is None:
            raise ValueError(f"{name} must be an input for {year}")
        return values

    # The frozen dataclass still holds a mutable DataFrame.
    _check_benefits(options.benefits)
    benefits = _align(options.benefits, ids, "Senior benefits")
    inputs = {}
    for name in SOCIAL_SECURITY_BENEFITS:
        required_input(name)
        inputs[name, year] = benefits[name].to_numpy(dtype=float, copy=True)

    if options.survey_medicare:
        reported = (
            (required_input("age") < 65)
            & (inputs["social_security_disability", year] > 0)
            & required_input("takes_up_medicare_if_eligible")
        )
        months = "months_receiving_social_security_disability"
        values = sim.get_array(months, year)
        if values is None:
            values = sim.get_holder(months).default_array()
        inputs[months, year] = np.where(reported, 24, values)
    return inputs


def _check_stored_inputs(sim, year):
    """Reject dataset columns that would override the run's calculations."""
    for name in sim.input_variables:
        if name in STORED_FORMULA_INPUTS:
            continue
        variable = sim.tax_benefit_system.variables[name]
        # Core also computes sums such as social_security without a formula method.
        if (
            variable.get_formula(str(year)) is not None
            or variable.get_formula(f"{year}-12-31") is not None
            or variable.adds
            or variable.subtracts
        ):
            raise ValueError(f"Stored input {name} overrides a formula for {year}")


_hook_lock = Lock()


@contextmanager
def managed_arm(
    arm: str,
    *,
    pricing: Pricing | None = None,
    direct_in_b: pd.DataFrame | None = None,
    seed: int | None = None,
    senior_inputs: SeniorInputs | None = None,
):
    """Wrap one synchronous PolicyEngineUSLatest.run with no policy or dynamic.

    Supply P pricing to all dependent arms. For R also supply the seed and
    B's boolean frame indexed by person ID with YYYY-MM columns. Optional
    senior inputs apply to every arm, including P. Read monthly
    results from the yielded handle's simulation. Use run directly because
    the managed output cache key does not identify these structural reforms.
    """
    from policyengine.tax_benefit_models.us.legacy_inputs import _record_input_variables
    from policyengine.tax_benefit_models.us.model import PolicyEngineUSLatest

    if (arm == "P") != (pricing is None):
        raise ValueError("Only P runs without P pricing")
    if (arm == "R") != (direct_in_b is not None) or (arm == "R") != (seed is not None):
        raise ValueError("Only R takes B tests and a seed, and requires both")
    reform = arm_reform(arm)
    run = ArmRun()
    owner = get_ident()
    started = False

    def build(self, microsim, dataset, system):
        nonlocal started
        if get_ident() != owner:
            return original(self, microsim, dataset, system)
        if started:
            raise RuntimeError("A managed arm allows only one build")
        started = True
        if (
            microsim.branch_name == "baseline"
            or "baseline" in microsim.branches
            or microsim.compares_with_current_law
            or system is not microsim.tax_benefit_system
        ):
            raise ValueError("Expected a single run on its own system without a policy")
        if senior_inputs is not None and senior_inputs.survey_medicare:
            # Core casts even NaN to True when it builds the boolean input.
            name = "takes_up_medicare_if_eligible"
            people = dataset.data.person
            if name not in people:
                raise ValueError(f"{name} must be an input for {dataset.year}")
            if not people[name].isin([0, 1]).all():
                raise ValueError(f"{name}: expected 0 or 1")
        if reform is not None:
            microsim.apply_reform(reform)
        renames = original(self, microsim, dataset, system)
        _check_stored_inputs(microsim, dataset.year)
        inputs = {}
        if pricing is not None:
            # No baseline branch is needed. Pin the price on the actual
            # simulation before even the first cost calculation.
            ids = pd.Index(microsim.populations["person"].ids)
            inputs = _person_inputs(ids, dataset.year, pricing, direct_in_b, seed)
        if senior_inputs is not None:
            inputs.update(_senior_inputs(microsim, dataset.year, senior_inputs))
        if inputs:
            for (name, period), values in inputs.items():
                microsim.set_input(name, period, values)
            # Model copies used by other formulas retain only registered inputs.
            _record_input_variables(microsim, dict.fromkeys(name for name, _ in inputs))
        _check_arm(microsim.tax_benefit_system, arm, dataset.year)
        run.simulation = microsim
        return renames

    if not _hook_lock.acquire(blocking=False):
        raise RuntimeError("A managed arm is already active")
    original = PolicyEngineUSLatest._build_simulation_from_dataset
    try:
        PolicyEngineUSLatest._build_simulation_from_dataset = build
        yield run
        if run.simulation is None:
            raise RuntimeError("Managed arm did not build a simulation")
    finally:
        PolicyEngineUSLatest._build_simulation_from_dataset = original
        _hook_lock.release()
