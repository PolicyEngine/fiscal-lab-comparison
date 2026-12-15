"""Checks on fabricated households using the pinned PolicyEngine formulas."""

import gc
import weakref
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from policyengine_us import Simulation
from policyengine_us.system import system

from fiscal_lab_comparison import matched
from fiscal_lab_comparison.matched import (
    DENOMINATOR,
    SOCIAL_SECURITY_BENEFITS,
    Pricing,
    SeniorInputs,
    _person_inputs,
    arm_reform,
    managed_arm,
    person_draw,
)

YEAR = 2030
MONTHS = tuple(f"{YEAR}-{month:02d}" for month in range(1, 13))
LIMIT = "medicaid_optional_senior_or_disabled_income_limit"
OPTIONAL = "is_optional_senior_or_disabled_for_medicaid"
COUNTABLE = "medicaid_optional_senior_or_disabled_countable_income"


def situation(households, years=(YEAR,), *, state_variable="state_code"):
    def by_year(value):
        # PolicyEngine serializes the situation as JSON.
        if isinstance(value, np.generic):
            value = value.item()
        return dict.fromkeys(years, value)

    groups = ("households", "families", "spm_units", "tax_units")
    result = {key: {} for key in ("people", "marital_units", *groups)}
    for state, people, couples in households:
        name = next(iter(people))
        for person, inputs in people.items():
            result["people"][person] = {
                key: by_year(value) for key, value in inputs.items()
            }
        for group in groups:
            result[group][name] = {"members": list(people)}
        result["households"][name][state_variable] = by_year(state)
        married = {person for couple in couples for person in couple}
        singles = [(person,) for person in people if person not in married]
        for unit in (*couples, *singles):
            result["marital_units"][unit[0]] = {"members": list(unit)}
    return result


def category_names(sim, month):
    # Core can load its own copy of the country enum class.
    return [value.name for value in sim.calculate("msp_category", month).decode()]


def participation_households():
    payer = {
        "age": 70,
        "social_security_retirement": 30_000,
        "medicare_quarters_of_coverage": 20,
        "takes_up_medicaid_if_eligible": False,
    }
    cases = {
        "accepts": payer,
        "declines": payer,
        "continues": dict(payer, social_security_retirement=19_000),
        "reported": dict(payer, health_insurance_premiums=1_234),
        "full": dict(payer, takes_up_medicaid_if_eligible=True),
        "mixed": payer,
        "no_medicare": dict(payer, takes_up_medicare_if_eligible=False),
        "assets": dict(payer, ssi_countable_resources=100_000),
        "no_medicare_continues": dict(
            payer,
            social_security_retirement=19_000,
            takes_up_medicare_if_eligible=False,
        ),
    }
    inputs = situation([("TX", {name: person}, ()) for name, person in cases.items()])
    # In January alone, mixed also qualifies in B. Supplying a monthly
    # variable requires values for the entire person vector that month.
    for name, person in cases.items():
        income = 19_000 if name == "mixed" else person["social_security_retirement"]
        inputs["people"][name]["msp_countable_income"] = {MONTHS[0]: income / 12 - 20}
    return inputs


def msp_results(sim):
    annual = (
        LIMIT,
        "msp_fpg",
        "msp_part_a_premium_coverage",
        "msp_part_b_premium_coverage",
        "medicare_part_a_premium",
        "medicare_part_b_premium",
        "msp_cost",
        "msp_federal_cost",
        "medicaid_enrolled",
        "medical_expense_health_insurance_premiums",
    )
    result = {v: sim.calculate(v, YEAR).copy() for v in annual}
    for month in MONTHS:
        result["category", month] = category_names(sim, month)
        for v in ("msp_benefit_value", "qmb_cost_sharing", "msp_direct_test"):
            result[v, month] = sim.calculate(v, month).copy()
    return result


@pytest.fixture(scope="class")
def participation():
    baseline = Simulation(situation=participation_households(), reform=arm_reform("B"))
    tests = {}
    for month in MONTHS:
        tests[month] = baseline.calculate("msp_direct_test", month).copy()
        names = category_names(baseline, month)
        assert names[2] == names[8] == "SLMB"
    for variable in (
        "medicare_enrolled",
        "msp_part_a_premium_coverage",
        "msp_part_b_premium_coverage",
    ):
        amounts = baseline.calculate(variable, YEAR)
        np.testing.assert_array_equal(amounts[[6, 8]], [0, 0])
    del baseline
    gc.collect()
    all_in = Simulation(situation=participation_households(), reform=arm_reform("R100"))
    reference = msp_results(all_in)
    del all_in
    gc.collect()
    reform = Simulation(situation=participation_households(), reform=arm_reform("R"))
    for month, in_b in tests.items():
        reform.set_input("msp_direct_test_in_b", month, in_b)
    yield reform, reference
    del reform
    gc.collect()


class TestParticipation:
    def test_part_b_with_enrollment_input_without_medicare_eligibility(self):
        # The bundle otherwise zeros the base premium for ineligible people,
        # which would hide any difference between the two coverage formulas.
        person = {"age": 50, "medicare_enrolled": True, "base_part_b_premium": 2_400}
        inputs = situation([("TX", {"enrolled": person}, ())])
        coverage = {}
        for arm in ("B", "R100", "R"):
            sim = Simulation(situation=inputs, reform=arm_reform(arm))
            if arm == "R":
                sim.set_input("msp_draw", YEAR, np.array([0.99]))
                for month, values in tests.items():
                    sim.set_input("msp_direct_test_in_b", month, values)
            assert sim.calculate("medicare_enrolled", YEAR)[0]
            assert not sim.calculate("is_medicare_eligible", YEAR)[0]
            if arm == "B":
                tests = {m: sim.calculate("msp_direct_test", m).copy() for m in MONTHS}
                assert not any(values[0] for values in tests.values())
            coverage[arm] = sim.calculate("msp_part_b_premium_coverage", YEAR)[0]
            del sim
            gc.collect()
        assert coverage["B"] == coverage["R100"] == 2_400
        assert coverage["R"] == coverage["R100"]

    def test_medicaid_eligible_without_a_b_category_keeps_qmb(self):
        """The spec reports this group of B passers without a category separately."""
        person = {
            "age": 70,
            "social_security_retirement": 10_000,
            "takes_up_medicaid_if_eligible": False,
        }
        inputs = situation([("TX", {"overlap": person}, ())])
        # Isolate the QI income band in B while keeping Medicaid eligibility.
        inputs["people"]["overlap"]["msp_countable_income"] = dict.fromkeys(
            MONTHS, 1.25 * lines()[0] / 12
        )
        baseline = Simulation(situation=inputs, reform=arm_reform("B"))
        assert baseline.calculate("is_medicaid_eligible", YEAR)[0]
        assert not baseline.calculate("medicaid_enrolled", YEAR)[0]
        tests = {m: baseline.calculate("msp_direct_test", m).copy() for m in MONTHS}
        for month, values in tests.items():
            assert values[0]
            assert category_names(baseline, month) == ["NONE"]
        del baseline
        gc.collect()

        reform = Simulation(situation=inputs, reform=arm_reform("R"))
        reform.set_input("msp_draw", YEAR, np.array([0.99]))
        for month, values in tests.items():
            reform.set_input("msp_direct_test_in_b", month, values)
        for month in MONTHS:
            assert not reform.calculate("msp_entrant_declines", month)[0]
            assert category_names(reform, month) == ["QMB"]
        del reform
        gc.collect()

    @pytest.mark.parametrize("draw", [0.55, 0.99, 0.54])
    def test_medicare_eligible_without_enrollment(self, participation, draw):
        reform, reference = participation
        sim = reform.get_branch(f"unenrolled-{draw}")
        ids = list(sim.populations["person"].ids)
        sim.set_input("msp_draw", YEAR, np.full(len(ids), draw))
        entrant = ids.index("no_medicare")
        continuing = ids.index("no_medicare_continues")
        for month in MONTHS:
            category = reference["category", month][entrant]
            assert category == "QMB"
            names = category_names(sim, month)
            assert names[entrant] == (category if draw < 0.55 else "NONE")
            assert names[continuing] == "QMB"
            np.testing.assert_array_equal(
                sim.calculate("msp_direct_test_in_b", month),
                [0, 0, 1, 0, 0, month == MONTHS[0], 0, 0, 1],
            )
        for variable in ("msp_cost", "msp_federal_cost"):
            cost = reference[variable][entrant]
            assert cost > 0
            expected = cost if draw < 0.55 else 0
            assert sim.calculate(variable, YEAR)[entrant] == expected
        for variable in ("msp_part_a_premium_coverage", "msp_part_b_premium_coverage"):
            for person in (entrant, continuing):
                assert reference[variable][person] == 0
                assert sim.calculate(variable, YEAR)[person] == 0

    def test_draw_moves_category_coverage_paid_premiums_and_msp_cost(
        self, participation
    ):
        base, _ = participation
        reform = base.get_branch("threshold")
        draws = [0.54, 0.55] + [0.99] * 7
        reform.set_input("msp_draw", YEAR, np.array(draws))
        parameters = system.parameters
        medicare = parameters(str(YEAR)).gov.hhs.medicare
        part_a = 12 * medicare.part_a.full_premium
        part_b = 12 * medicare.part_b.base_premium
        sharing = sum(
            parameters(month).calibration.gov.hhs.medicare.per_capita_cost
            * parameters(month).gov.hhs.medicare.savings_programs.qmb.cost_sharing_rate
            / 12
            for month in MONTHS
        )
        assert part_a > 0 and part_b > 0 and sharing > 0
        total = part_a + part_b + sharing
        np.testing.assert_allclose(
            reform.calculate("msp_cost", YEAR)[:2], [total, 0], atol=0.01
        )
        for month in MONTHS:
            np.testing.assert_array_equal(
                reform.calculate("msp_direct_test", month), [1, 1, 1, 1, 1, 1, 1, 0, 1]
            )
            np.testing.assert_array_equal(
                reform.calculate("msp_entrant_declines", month),
                [0, 1, 0, 1, 1, month != MONTHS[0], 1, 0, 0],
            )
            names = category_names(reform, month)
            assert names[:5] == ["QMB", "NONE", "QMB", "NONE", "NONE"]
            assert names[5] == ("QMB" if month == MONTHS[0] else "NONE")
        for variable, expected in {
            "msp_part_a_premium_coverage": [part_a, 0, part_a, 0, 0, part_a / 12],
            "msp_part_b_premium_coverage": [part_b, 0, part_b, 0, 0, part_b / 12],
            "medicare_part_a_premium": [0, part_a, 0, part_a, part_a, part_a * 11 / 12],
            "medicare_part_b_premium": [0, part_b, 0, part_b, part_b, part_b * 11 / 12],
            "medical_expense_health_insurance_premiums": [0, part_b, 0, 1_234, part_b],
        }.items():
            np.testing.assert_allclose(
                reform.calculate(variable, YEAR)[: len(expected)], expected, atol=0.01
            )
        assert named(reform, "medicaid_enrolled")["full"]
        assert named(reform, "msp_cost")["full"] == 0

    def test_zero_draws_equal_r100(self, participation):
        reform, reference = participation
        sim = reform.get_branch("zero")
        sim.set_input("msp_draw", YEAR, np.zeros(9))
        for key, value in msp_results(sim).items():
            np.testing.assert_array_equal(value, reference[key], err_msg=str(key))
        assert named(sim, "msp_cost")["full"] == 0
        assert (
            named(sim, "medical_expense_health_insurance_premiums")["reported"] == 1_234
        )

    def test_high_draws_exclude_every_entrant_only(self, participation):
        reform, _ = participation
        sim = reform.get_branch("high")
        sim.set_input("msp_draw", YEAR, np.full(9, 0.99))
        for month in MONTHS:
            entrants = sim.calculate("msp_direct_test", month) & ~sim.calculate(
                "msp_direct_test_in_b", month
            )
            assert entrants.any()
            np.testing.assert_array_equal(
                sim.calculate("msp_entrant_declines", month), entrants
            )
            assert set(np.array(category_names(sim, month))[entrants]) == {"NONE"}
            assert category_names(sim, month)[2] == "QMB"
        for name in (
            "msp_part_a_premium_coverage",
            "msp_part_b_premium_coverage",
            "msp_cost",
        ):
            amounts = named(sim, name)
            assert amounts["continues"] > 0
            for person in ("accepts", "declines", "reported", "full"):
                assert amounts[person] == 0

    def test_direct_part_b_input_is_preserved(self, participation):
        reform, _ = participation
        sim = reform.get_branch("direct")
        sim.set_input("medicare_part_b_premium", YEAR, np.full(9, 999.0))
        sim.set_input("msp_draw", YEAR, np.array([0, 0.99] * 4 + [0.99]))
        assert category_names(sim, MONTHS[0])[:2] == ["QMB", "NONE"]
        np.testing.assert_array_equal(
            sim.calculate("medicare_part_b_premium", YEAR)[:2], [999, 999]
        )


def synthetic_people(order):
    # Person 66 is a new MSP entrant without Medicare or full Medicaid enrollment.
    # 77 and 88 are married. 99 is an unmarried parent in their SPM unit.
    ids = [11, 22, 33, 44, 55, 66, 77, 88, 99]
    tx, ca = 48, 6
    return pd.DataFrame(
        {
            "state_fips": [tx, tx, tx, ca, ca, tx, tx, tx, tx],
            "age": [70, 70, 70, 70, 70, 70, 68, 67, 90],
            "social_security_retirement": [
                10_000, 19_000, 30_000, 10_000, 30_000, 30_000, 18_000, 19_000, 22_000
            ],
            "medicare_quarters_of_coverage": [40, 40, 40, 40, 40, 40, 20, 40, 20],
            "takes_up_medicaid_if_eligible": [i != 66 for i in ids],
            "takes_up_medicare_if_eligible": [i != 66 for i in ids],
        },
        index=ids,
    ).loc[order]


def synthetic_dataset(order):
    """Person and group rows use different orders."""
    from microdf import MicroDataFrame
    from policyengine.tax_benefit_models.us import PolicyEngineUSDataset, USYearData

    ids = sorted(order)
    people = synthetic_people(ids)
    people["person_id"] = ids
    # Keep the two states' price denominators distinct even for equal costs.
    people["person_weight"] = people["person_id"].map({11: 2, 44: 7}).fillna(1.0)
    tables = {}
    for entity in ("household", "spm_unit", "family", "tax_unit", "marital_unit"):
        key = f"{entity}_id"
        weight = f"{entity}_weight"
        members = {88: 77}
        if entity in ("household", "spm_unit", "family"):
            members[99] = 77
        people[key] = people["person_id"].replace(members)
        groups = pd.DataFrame({key: people[key].unique(), weight: 1.0})
        if entity == "household":
            groups["state_fips"] = people.pop("state_fips").loc[groups[key]].to_numpy()
        tables[entity] = MicroDataFrame(groups.iloc[::-1], weights=weight)
    tables["person"] = MicroDataFrame(
        people.loc[order].reset_index(drop=True), weights="person_weight"
    )
    return PolicyEngineUSDataset(
        name="Synthetic",
        description="Fabricated households for the matched-arm test",
        year=YEAR,
        data=USYearData(**tables),
    )


def build_arm(arm, order, *, dataset=None, **kwargs):
    """Call the real builder offline. run() fetches a certification manifest."""
    from policyengine.tax_benefit_models.us import PolicyEngineUSLatest
    from policyengine_us import Microsimulation

    # Same in-memory constructor as PolicyEngineUSLatest.run.
    class InputMicrosimulation(Microsimulation):
        default_dataset = None

    model = PolicyEngineUSLatest()
    if dataset is None:
        dataset = synthetic_dataset(order)
    sim = InputMicrosimulation(situation={}, default_input_period=YEAR)
    original = PolicyEngineUSLatest._build_simulation_from_dataset
    with managed_arm(arm, **kwargs) as run:
        build = model._build_simulation_from_dataset
        assert build(sim, dataset, sim.tax_benefit_system) == {}
        assert run.simulation is sim
        with pytest.raises(RuntimeError, match="only one build"):
            build(sim, dataset, sim.tax_benefit_system)
    assert PolicyEngineUSLatest._build_simulation_from_dataset is original
    return run.simulation


def person_series(sim, variable, period=YEAR):
    # These are ID-keyed inputs and individual assertions, never aggregates.
    return pd.Series(
        sim.calculate(variable, period, map_to="person", use_weights=False),
        index=sim.populations["person"].ids,
    )


@pytest.fixture(scope="module")
def senior_adjustment():
    # Reuse one object across all five arms, with IDs in a different order.
    benefits = pd.DataFrame(
        {
            "social_security_dependents": [0, 0, 0, 0, 0, 800, 0],
            "social_security_survivors": [0, 0, 0, 2_500, 0, 0, 0],
            "social_security_disability": [1_500, 0, 4_000, 0, 3_000, 5_000, 3_000],
            "social_security_retirement": [8_000, 0, 0, 17_000, 0, 0, 0],
        },
        index=[11, 22, 33, 44, 55, 66, 77],
    )
    return SeniorInputs(YEAR, benefits, True)


@pytest.mark.parametrize(
    "arm, survey, stored_months",
    [
        ("P", None, True),
        ("P", True, True),
        ("P", True, False),
        ("B", True, True),
        ("N", True, True),
        ("R100", True, True),
        ("R", True, True),
        ("R", False, True),
    ],
)
def test_managed_senior_inputs(arm, survey, stored_months, senior_adjustment):
    ids = [33, 11, 66, 22, 44, 77, 55]
    dataset = synthetic_dataset(ids)
    people = dataset.data.person
    months = "months_receiving_social_security_disability"
    people["age"] = [50, 70, 50, 50, 70, 50, 50]
    people["social_security_retirement"] = [0, 10_000, 0, 0, 20_000, 0, 0]
    people["social_security_disability"] = [5_000, 2_000, 6_000, 0, 0, 0, 0]
    people["social_security_survivors"] = [0, 0, 0, 0, 3_000, 0, 0]
    people["social_security_dependents"] = [0, 0, 1_000, 0, 0, 0, 0]
    if stored_months:
        people[months] = [0, 9, 5, 7, 0, 0, 0]
    # 55 and 77 both gain disability benefits. Only 55 reports Medicare.
    people["takes_up_medicare_if_eligible"] = [i not in (66, 77) for i in ids]
    before = pd.DataFrame(people).copy(deep=True)
    original = senior_adjustment.benefits.copy()
    options = None
    if survey is not None:
        options = senior_adjustment if survey else SeniorInputs(YEAR, original, False)
    kwargs = {}
    if arm != "P":
        kwargs["pricing"] = Pricing(YEAR, pd.Series(2, index=ids))
    if arm == "R":
        kwargs.update(
            direct_in_b=pd.DataFrame(False, index=ids, columns=MONTHS),
            seed=3,
        )
    sim = build_arm(arm, ids, dataset=dataset, senior_inputs=options, **kwargs)
    if options is None:
        expected = before.set_index("person_id")
        totals = [5_000, 12_000, 7_000, 0, 23_000, 0, 0]
    else:
        expected = original
        totals = [4_000, 9_500, 5_800, 0, 19_500, 3_000, 3_000]
    for name in SOCIAL_SECURITY_BENEFITS:
        np.testing.assert_array_equal(
            person_series(sim, name).loc[ids], expected.loc[ids, name]
        )
    for name in ("social_security", "ssi_unearned_income"):
        np.testing.assert_array_equal(person_series(sim, name).loc[ids], totals)
    credited = 24 if survey else 0
    expected_months = (
        [credited, 9, 5, 7, 0, 0, credited] if stored_months else [24, 0, 0, 0, 0, 0, 24]
    )
    np.testing.assert_array_equal(person_series(sim, months).loc[ids], expected_months)
    for name in ("is_medicare_eligible", "medicare_enrolled"):
        np.testing.assert_array_equal(
            person_series(sim, name).loc[ids],
            [bool(survey), 1, 0, 0, 1, 0, bool(survey)],
        )
    pd.testing.assert_frame_equal(pd.DataFrame(people), before)
    pd.testing.assert_frame_equal(senior_adjustment.benefits, original)
    del sim
    gc.collect()


def test_managed_senior_inputs_copy_and_identity():
    benefits = pd.DataFrame(1.0, index=[11], columns=SOCIAL_SECURITY_BENEFITS)
    options = SeniorInputs(YEAR, benefits, True)
    other = SeniorInputs(YEAR, benefits, True)
    assert options != other
    assert len({options, other}) == 2
    benefits.iloc[0, 0] = 99
    assert options.benefits.iloc[0, 0] == 1


@pytest.mark.parametrize(
    "year, survey, field",
    [(YEAR, "False", "survey_medicare"), (True, True, "year"), (2031.0, True, "year")],
)
def test_managed_senior_input_types(year, survey, field):
    benefits = pd.DataFrame(1.0, index=[11], columns=SOCIAL_SECURITY_BENEFITS)
    with pytest.raises(TypeError, match=field):
        SeniorInputs(year, benefits, survey)


@pytest.mark.parametrize("missing", ["age", "takes_up_medicare_if_eligible"])
def test_managed_medicare_requires_stored_inputs(missing):
    dataset = synthetic_dataset([11])
    for name in SOCIAL_SECURITY_BENEFITS:
        dataset.data.person[name] = 0
    del dataset.data.person[missing]
    benefits = pd.DataFrame(1.0, index=[11], columns=SOCIAL_SECURITY_BENEFITS)
    with pytest.raises(ValueError, match=f"{missing} must be an input for {YEAR}"):
        build_arm(
            "P", [11], dataset=dataset, senior_inputs=SeniorInputs(YEAR, benefits, True)
        )
    gc.collect()
    sim = build_arm(
        "P", [11], dataset=dataset, senior_inputs=SeniorInputs(YEAR, benefits, False)
    )
    assert sim.get_array("social_security_disability", YEAR)[0] == 1
    assert sim.get_array("months_receiving_social_security_disability", YEAR) is None
    del sim
    gc.collect()


@pytest.mark.parametrize("flag", [np.nan, 2, -1, 0.5])
def test_managed_rejects_nonbinary_medicare_flag(flag):
    ids = [11, 22]
    dataset = synthetic_dataset(ids)
    for name in SOCIAL_SECURITY_BENEFITS:
        dataset.data.person[name] = 0
    dataset.data.person["takes_up_medicare_if_eligible"] = [1, flag]
    benefits = pd.DataFrame(1.0, index=ids, columns=SOCIAL_SECURITY_BENEFITS)
    with pytest.raises(
        ValueError, match="takes_up_medicare_if_eligible: expected 0 or 1"
    ):
        build_arm(
            "P", ids, dataset=dataset, senior_inputs=SeniorInputs(YEAR, benefits, True)
        )
    gc.collect()


@pytest.mark.parametrize(
    "name, value",
    [
        ("social_security", 100),
        ("ssi_countable_resources", 100),
        ("medicare_enrolled", True),
        ("is_medicare_eligible", True),
    ],
)
def test_managed_rejects_stored_formulas(name, value):
    dataset = synthetic_dataset([11])
    dataset.data.person[name] = value
    with pytest.raises(ValueError, match=f"Stored input {name} "):
        build_arm("P", [11], dataset=dataset)
    gc.collect()


@pytest.mark.parametrize(
    "starts, adds, subtracts",
    [
        pytest.param("2030-07-01", None, None, id="july"),
        pytest.param(None, None, ["offset"], id="subtracts"),
        pytest.param(None, "gov.example.components", None, id="adds-path"),
    ],
)
def test_managed_rejects_stored_calculations(starts, adds, subtracts):
    variable = SimpleNamespace(
        get_formula=lambda date: sum if starts and date >= starts else None,
        adds=adds,
        subtracts=subtracts,
    )
    sim = SimpleNamespace(
        input_variables=["computed"],
        tax_benefit_system=SimpleNamespace(variables={"computed": variable}),
    )
    with pytest.raises(ValueError, match="Stored input computed overrides a formula"):
        matched._check_stored_inputs(sim, YEAR)


def test_managed_allows_stored_weeks_worked():
    dataset = synthetic_dataset([11])
    dataset.data.person["weeks_worked"] = 20
    sim = build_arm("P", [11], dataset=dataset)
    assert sim.get_array("weeks_worked", YEAR)[0] == 20
    del sim
    gc.collect()


def test_managed_rejects_invalid_senior_inputs():
    benefits = pd.DataFrame(0.0, index=[11, 22], columns=SOCIAL_SECURITY_BENEFITS)
    first, second, *_ = SOCIAL_SECURITY_BENEFITS
    for invalid in (
        0.8,
        benefits.drop(columns=first),
        benefits.assign(extra=0),
        pd.concat([benefits, benefits[[second]]], axis=1),
        benefits.rename(index={22: 11}),
        benefits.rename(index={22: None}),
        *(benefits.assign(**{first: v}) for v in (-1, np.nan, np.inf, -np.inf)),
    ):
        with pytest.raises(ValueError):
            SeniorInputs(YEAR, invalid, True)


def test_managed_senior_run_checks():
    benefits = pd.DataFrame(0.0, index=[11, 22], columns=SOCIAL_SECURITY_BENEFITS)
    options = SeniorInputs(YEAR, benefits, False)
    stored = dict.fromkeys(SOCIAL_SECURITY_BENEFITS, np.zeros(2))
    person = SimpleNamespace(ids=[11, 22])
    sim = SimpleNamespace(
        populations={"person": person},
        input_variables=set(stored),
        get_array=lambda name, year: stored.get(name),
    )
    with pytest.raises(ValueError, match="year"):
        matched._senior_inputs(sim, YEAR + 1, options)
    for ids in ([11], [11, 22, 33], [11, 33], [11, 11], [11, None]):
        person.ids = ids
        with pytest.raises(ValueError, match="person IDs"):
            matched._senior_inputs(sim, YEAR, options)
    person.ids = [11, 22]
    for name in SOCIAL_SECURITY_BENEFITS:
        sim.input_variables.remove(name)
        with pytest.raises(ValueError, match=name):
            matched._senior_inputs(sim, YEAR, options)
        sim.input_variables.add(name)
        amount = stored.pop(name)
        with pytest.raises(ValueError, match=name):
            matched._senior_inputs(sim, YEAR, options)
        stored[name] = amount

    for value, message in [(-1, "nonnegative"), (np.nan, "finite")]:
        options.benefits.iloc[0, 0] = value
        with pytest.raises(ValueError, match=message):
            matched._senior_inputs(sim, YEAR, options)


@pytest.mark.parametrize("arm", ["N", "R100", "R"])
def test_arm_reform_returns_a_fresh_copy(arm):
    def poverty_line():
        reform = arm_reform(arm)
        return reform if arm == "N" else reform[0]

    line = poverty_line()
    original = deepcopy(line)
    path = "gov.usda.snap.income.deductions.standard.CONTIGUOUS_US.2"
    line[path]["2030-10-01.2031-09-30"] += 1

    assert poverty_line() == original
    assert matched._poverty_line() == original


@pytest.mark.parametrize("arm", ["N", "R100", "R"])
def test_managed_check_arm_each_year(arm):
    reformed = system.derive_reform_system(arm_reform(arm))
    line = reformed.parameters.gov.hhs.fpg.additional_person.HI
    for year in range(2030, 2037):
        matched._check_arm(reformed, arm, year)
        original = line(str(year))
        try:
            line.update(period=str(year), value=original + 1)
            with pytest.raises(
                ValueError, match=rf"{arm} {year}-01-01 fpg\.additional_person\.HI"
            ):
                matched._check_arm(reformed, arm, year)
        finally:
            line.update(period=str(year), value=original)
    del line, reformed
    gc.collect()


@pytest.mark.parametrize(
    "start, months, year",
    [
        ("1992-01", 12, 2031),
        ("2023-01", 12, 2031),
        ("2029-10", 3, 2030),
        ("2030-01", 9, 2031),
        ("2030-03", 1, 2031),
        ("2030-07", 1, 2031),
        ("2030-10", 3, 2031),
        ("2031-03", 1, 2031),
        ("2031-07", 1, 2031),
        ("2031-10", 3, 2031),
    ],
)
def test_managed_check_arm_guideline_dates(start, months, year):
    run = system.derive_reform_system(arm_reform("N"))
    line = run.parameters.gov.hhs.fpg.first_person.AK
    instant = f"{start}-01"
    line.update(period=f"month:{start}:{months}", value=line(instant) + 1)
    with pytest.raises(ValueError, match=rf"N {instant} fpg\.first_person\.AK is "):
        matched._check_arm(run, "N", year)
    del line, run
    gc.collect()


def test_managed_check_arm_baseline_tree():
    tree = weakref.ref(matched._baseline_parameters())
    current = system.parameters.gov.hhs.fpg.first_person.HI
    assert tree().gov.hhs.fpg.first_person.HI is not current
    assert tree().gov.hhs.fpg.first_person.HI.values_list is not current.values_list

    matched._plain_values.cache_clear()
    matched._check_arm(system, "P", YEAR)
    assert tree() is None


@pytest.fixture
def writable_current_law(monkeypatch):
    # Updating even a restored value marks the tree as modified and prevents
    # later derivations. Discard that tree after testing the shared system.
    tree = system.derive_reform_system(None).parameters
    with monkeypatch.context() as patch:
        patch.setattr(matched.current_law, "parameters", tree)
        yield matched.current_law
    assert system.can_derive_reform_systems()


def test_managed_rejects_current_law_guideline_write(writable_current_law):
    # A snapshot taken before the write could mask a shared source.
    matched._plain_values.cache_clear()
    line = writable_current_law.parameters.gov.hhs.fpg.first_person.HI
    original = line(str(YEAR))
    try:
        line.update(period=str(YEAR), value=original + 1)
        with pytest.raises(ValueError, match=rf"P {YEAR}-01-01 fpg\.first_person\.HI"):
            matched._check_arm(system, "P", YEAR)
    finally:
        line.update(period=str(YEAR), value=original)
    matched._check_arm(system, "P", YEAR)
    assert matched._baseline_parameters.cache_info().currsize == 0


@pytest.mark.parametrize("month", ["2031-03", "2031-12"])
def test_managed_rejects_one_month_deduction(writable_current_law, month):
    matched._plain_values.cache_clear()
    standard = writable_current_law.parameters.gov.usda.snap.income.deductions.standard
    line = standard.AK.children["3"]
    original = line(month)
    try:
        line.update(period=month, value=original + 1)
        with pytest.raises(ValueError, match=rf"P {month}-01 .*standard\.AK\.3 "):
            matched._check_arm(system, "P", 2031)
    finally:
        line.update(period=month, value=original)
    matched._check_arm(system, "P", 2031)


@pytest.mark.parametrize(
    "arm, name",
    [
        ("B", LIMIT),
        ("P", LIMIT),
        ("R", "msp_category"),
        ("R", "msp_part_a_premium_coverage"),
        ("R", "msp_part_b_premium_coverage"),
        ("R100", "msp_category"),
    ],
)
def test_managed_check_arm_formula(arm, name):
    run = system.derive_reform_system(arm_reform(arm))
    matched._check_arm(run, arm, YEAR)
    if arm in ("P", "R100"):
        run.update_variable(getattr(matched, name))
    else:
        run.variables[name] = system.variables[name]
    with pytest.raises(ValueError, match=f"wrong formula for {name}"):
        matched._check_arm(run, arm, YEAR)
    del run
    gc.collect()


PARTICIPATION_FORMULAS = ("msp_direct_test", "msp_entrant_declines")
PARTICIPATION_INPUTS = ("msp_direct_test_in_b", "msp_draw")
WRAPPED_RULES = (
    LIMIT,
    "msp_fpg",
    "msp_category",
    "msp_part_a_premium_coverage",
    "msp_part_b_premium_coverage",
)


@pytest.fixture(scope="module")
def managed_r_system():
    run = system.derive_reform_system(arm_reform("R"))
    matched._check_arm(run, "R", YEAR)
    yield run
    del run
    gc.collect()


@pytest.mark.parametrize("name", PARTICIPATION_FORMULAS + PARTICIPATION_INPUTS)
def test_managed_rejects_unexpected_participation_variable(name):
    assert name not in system.variables
    run = system.derive_reform_system(None)
    run.update_variable(getattr(matched, name))
    with pytest.raises(ValueError, match=f"unexpected variable {name}"):
        matched._check_arm(run, "P", YEAR)
    del run
    gc.collect()


@pytest.mark.parametrize("name", PARTICIPATION_FORMULAS + PARTICIPATION_INPUTS)
def test_managed_requires_participation_variable(managed_r_system, monkeypatch, name):
    monkeypatch.delitem(managed_r_system.variables, name)
    with pytest.raises(ValueError, match=f"wrong formula for {name}"):
        matched._check_arm(managed_r_system, "R", YEAR)


@pytest.mark.parametrize("name", PARTICIPATION_FORMULAS + PARTICIPATION_INPUTS)
def test_managed_rejects_participation_formula(managed_r_system, monkeypatch, name):
    variable = managed_r_system.variables[name].clone()
    variable.formulas["2030-01-01"] = matched.msp_category.formula_2030
    monkeypatch.setitem(managed_r_system.variables, name, variable)
    with pytest.raises(ValueError, match=f"wrong formula for {name}"):
        matched._check_arm(managed_r_system, "R", YEAR)


@pytest.mark.parametrize("name", PARTICIPATION_INPUTS)
def test_managed_rejects_dated_input_formula(managed_r_system, monkeypatch, name):
    variable = managed_r_system.variables[name].clone()
    variable.formulas["2031-01-01"] = matched.msp_direct_test.formula_2030
    monkeypatch.setitem(managed_r_system.variables, name, variable)
    with pytest.raises(ValueError, match=f"wrong formula for {name}"):
        matched._check_arm(managed_r_system, "R", YEAR)


def test_managed_rejects_april_formula(managed_r_system, monkeypatch):
    variable = managed_r_system.variables["msp_category"].clone()
    variable.formulas["2030-04-01"] = matched.BaseMSPCategory.formula
    variable.formulas["2030-05-01"] = matched.msp_category.formula_2030
    monkeypatch.setitem(managed_r_system.variables, "msp_category", variable)
    with pytest.raises(ValueError, match="wrong formula for msp_category"):
        matched._check_arm(managed_r_system, "R", YEAR)


@pytest.mark.parametrize("name", ["msp_fpg", "msp_direct_test", "msp_draw"])
def test_managed_rejects_neutralized_variable(managed_r_system, monkeypatch, name):
    variable = managed_r_system.variables[name].clone()
    variable.is_neutralized = True
    monkeypatch.setitem(managed_r_system.variables, name, variable)
    with pytest.raises(ValueError, match=f"neutralized variable {name}"):
        matched._check_arm(managed_r_system, "R", YEAR)


def test_managed_rejects_abolished_variable():
    run = system.derive_reform_system(arm_reform("R"))
    run.parameters.gov.abolitions.msp_fpg.update(period=f"{YEAR}-04", value=True)
    with pytest.raises(ValueError, match=f"R {YEAR} has a neutralized variable msp_fpg"):
        matched._check_arm(run, "R", YEAR)
    del run
    gc.collect()


@pytest.mark.parametrize("name", WRAPPED_RULES)
@pytest.mark.parametrize("change", ["dated", "replacement", "class"])
def test_managed_rejects_plain_formula_drift(managed_r_system, monkeypatch, name, change):
    plain = system.variables[name].clone()
    date = "2031-01-01" if change == "dated" else next(iter(plain.formulas))
    plain.formulas[date] = matched.msp_direct_test.formula_2030
    if change == "class":
        monkeypatch.setattr(type(plain), "formula", plain.formulas[date])
    monkeypatch.setitem(system.variables, name, plain)
    with pytest.raises(ValueError, match=f"plain law formula for {name}"):
        matched._check_arm(managed_r_system, "R", YEAR)


@pytest.mark.parametrize(
    "arm, month, region, size",
    [
        ("P", "01", "CONTIGUOUS_US", "2"),
        ("B", "10", "CONTIGUOUS_US", "2"),
        ("N", "01", "GU", "6"),
        ("R100", "10", "VI", "1"),
        ("R", "10", "AK", "4"),
    ],
)
def test_managed_check_arm_snap(arm, month, region, size):
    year = 2032
    period = f"{year}-{month}"
    run = system.derive_reform_system(arm_reform(arm))
    matched._check_arm(run, arm, year)
    standard = run.parameters.gov.usda.snap.income.deductions.standard
    line = standard.children[region].children[size]
    path = f"gov.usda.snap.income.deductions.standard.{region}.{size}"
    if arm in ("P", "B"):
        # January uses the fiscal year that started the previous October.
        span = "2031-10-01.2032-09-30" if month == "01" else "2032-10-01.2033-09-30"
        wrong = arm_reform("N")[path][span]
        assert wrong != line(period)
    else:
        wrong = line(period) + 1
    line.update(period=period, value=wrong)
    with pytest.raises(
        ValueError, match=rf"{arm} {period}-01 .*standard\.{region}\.{size} "
    ):
        matched._check_arm(run, arm, year)
    del line, standard, run
    gc.collect()


@pytest.mark.parametrize("arm, missing", [("N", "fpg.first_person"), ("R100", "msp_fpg")])
def test_managed_checks_arm_by_value(monkeypatch, arm, missing):
    reform = None if arm == "N" else arm_reform("R100")[:-1]
    monkeypatch.setattr(matched, "arm_reform", lambda requested: reform)
    pricing = Pricing(YEAR, pd.Series([2], index=[11]))
    with pytest.raises(ValueError, match=missing):
        build_arm(arm, [11], pricing=pricing)
    gc.collect()


def test_managed_rejects_baseline_branch():
    from policyengine.tax_benefit_models.us import PolicyEngineUSLatest

    sim = Simulation(situation={})
    baseline = sim.get_branch("baseline")
    model = PolicyEngineUSLatest()
    dataset = synthetic_dataset([11])
    for candidate in (baseline, sim):
        with pytest.raises(ValueError, match="single run"), managed_arm("P"):
            model._build_simulation_from_dataset(
                candidate, dataset, candidate.tax_benefit_system
            )
    del candidate, baseline, sim
    gc.collect()


def test_managed_prices_and_monthly_inputs_follow_person_ids():
    p = build_arm("P", [55, 22, 11, 44, 33])
    assert "msp_direct_test" not in p.tax_benefit_system.variables
    line = person_series(p, "msp_fpg").sort_index()
    limit = person_series(p, LIMIT).sort_index()
    pricing = Pricing(YEAR, person_series(p, DENOMINATOR))
    # Only 11 in TX and 44 in CA enroll. The model computes their cost indices.
    costs = person_series(p, "medicaid_slcsp_cost_index_filled")
    tx_price, ca_price = 2 * costs[11], 7 * costs[44]
    assert tx_price > 0 and ca_price > 0 and tx_price != ca_price
    expected = [tx_price] * 3 + [ca_price] * 2
    np.testing.assert_allclose(pricing.denominator.sort_index(), expected)
    spending = p.tax_benefit_system.parameters(
        str(YEAR)
    ).calibration.gov.hhs.medicaid.totals.spending
    tx, ca = spending.TX, spending.CA
    del p, spending
    gc.collect()

    b = build_arm("B", [44, 33, 22, 55, 11], pricing=pricing)
    assert b.baseline is None
    assert DENOMINATOR in b.input_variables
    assert person_series(b, "medicaid_enrolled").loc[22]
    # B's own enrollment would also include person 22 in the denominator.
    assert person_series(b, "medicaid_cost_if_enrolled").loc[22] == pytest.approx(
        tx * costs[22] / tx_price
    )
    np.testing.assert_allclose(person_series(b, DENOMINATOR).sort_index(), expected)
    tests = pd.DataFrame({m: person_series(b, "msp_direct_test", m) for m in MONTHS})
    np.testing.assert_array_equal(tests[MONTHS[0]].sort_index(), [1, 1, 0, 1, 0])
    del b
    gc.collect()

    r = build_arm("R", [33, 55, 11, 22, 44], pricing=pricing, direct_in_b=tests, seed=3)
    assert {DENOMINATOR, "msp_direct_test_in_b", "msp_draw"} <= set(r.input_variables)
    np.testing.assert_allclose(
        person_series(r, "msp_fpg").sort_index(), line * 1.97, rtol=1e-6
    )
    np.testing.assert_allclose(person_series(r, DENOMINATOR).sort_index(), expected)
    assert person_series(r, "medicaid_cost_if_enrolled").loc[55] == pytest.approx(
        ca * costs[55] / ca_price
    )
    for month in MONTHS:
        pd.testing.assert_series_equal(
            person_series(r, "msp_direct_test_in_b", month).sort_index(),
            tests[month].sort_index(),
            check_names=False,
        )
        declines = person_series(r, "msp_entrant_declines", month).sort_index()
        np.testing.assert_array_equal(declines, [0, 0, 1, 0, 1])
    for i, draw in person_series(r, "msp_draw").items():
        assert draw == person_draw(3, i)
    del r
    gc.collect()

    plain = build_arm("P", [11, 22, 33, 44, 55])
    assert "msp_direct_test" not in plain.tax_benefit_system.variables
    np.testing.assert_array_equal(person_series(plain, "msp_fpg"), line)
    np.testing.assert_array_equal(person_series(plain, LIMIT), limit)
    np.testing.assert_allclose(person_series(plain, DENOMINATOR), expected)
    del plain
    gc.collect()


def test_managed_and_situation_routes_agree():
    ids = [11, 22, 33, 44, 55, 66, 77, 88, 99]
    seed = 3
    people = synthetic_people(ids)
    states = people.pop("state_fips")
    rows = people.to_dict("index")
    households = [(states[i], {str(i): rows[i]}, ()) for i in ids[:6]]
    family = {str(i): rows[i] for i in (77, 88, 99)}
    households.append((states[77], family, [("77", "88")]))
    inputs = situation(households, state_variable="state_fips")
    inputs["tax_units"]["77"]["members"].remove("99")
    inputs["tax_units"]["99"] = {"members": ["99"]}
    p = build_arm("P", ids)
    pricing = Pricing(YEAR, person_series(p, DENOMINATOR).copy())
    del p
    gc.collect()

    annual = (
        LIMIT,
        "msp_fpg",
        "msp_part_a_premium_coverage",
        "msp_part_b_premium_coverage",
        "medicare_part_b_premium",
        "msp_cost",
        "msp_federal_cost",
        "is_medicaid_eligible",
        "medicaid_enrolled",
        "medicaid_cost_if_enrolled",
    )
    checks = [(v, YEAR) for v in annual]
    checks.extend(("msp_category", month) for month in MONTHS)
    for month in ("2030-09", "2030-10"):
        checks.extend([("snap", month), ("snap_standard_deduction", month)])

    for arm in ("B", "N", "R100", "R"):
        sim = Simulation(situation=inputs, reform=arm_reform(arm))
        assert list(sim.populations["person"].ids) == [str(i) for i in ids]
        sim.set_input(DENOMINATOR, YEAR, pricing.denominator.loc[ids].to_numpy())
        if arm == "B":
            tests = {m: sim.calculate("msp_direct_test", m).copy() for m in MONTHS}
        if arm == "R":
            for month, values in tests.items():
                sim.set_input("msp_direct_test_in_b", month, values)
            draws = np.array([person_draw(seed, i) for i in ids])
            sim.set_input("msp_draw", YEAR, draws)
        expected = {
            (v, m): sim.calculate(v, m, map_to="person", decode_enums=True).copy()
            for v, m in checks
        }
        del sim
        gc.collect()

        kwargs = dict(direct_in_b=managed_tests, seed=seed) if arm == "R" else {}
        managed = build_arm(arm, ids, pricing=pricing, **kwargs)
        if arm == "B":
            managed_tests = pd.DataFrame(
                {m: person_series(managed, "msp_direct_test", m) for m in MONTHS}
            )
            for month in MONTHS:
                np.testing.assert_array_equal(
                    managed_tests.loc[ids, month],
                    tests[month],
                    err_msg=f"B msp_direct_test {month} for {ids}",
                )
        for (variable, period), values in expected.items():
            np.testing.assert_array_equal(
                person_series(managed, variable, period).loc[ids],
                values,
                err_msg=f"{arm} {variable} {period} for {ids}",
            )
        del managed
        gc.collect()


def test_managed_draw_is_stable_across_samples_and_orders():
    ids = list(range(500)) + [2**53 + 1, "member-8"]
    draws = {i: person_draw(7, i) for i in ids}
    assert all(
        0 <= value < 1 and np.float32(value) == value for value in draws.values()
    )
    # A fixed byte-level check catches a change of hash or seed encoding.
    assert person_draw(3, 33) == 0xB9F195 / 2**24
    for i in reversed(ids[::3]):
        assert person_draw(7, i) == draws[i]
    assert person_draw(7, 42.0) == draws[42] != person_draw(8, 42)


def test_managed_rejects_invalid_pricing_and_restores_builder():
    from policyengine.tax_benefit_models.us import PolicyEngineUSLatest

    builder = PolicyEngineUSLatest._build_simulation_from_dataset
    ids = [11, 22, 33, 44, 55]
    values = pd.Series([2, 2, 2, 7, 7], index=ids)
    with pytest.raises(ValueError, match="P year"):
        build_arm("B", ids, pricing=Pricing(2029, values))
    assert PolicyEngineUSLatest._build_simulation_from_dataset is builder
    for invalid in (
        values.drop(55),
        values.rename(index={55: 99}),
        values.rename(index={55: 44}),
        values.reindex([*ids, 66], fill_value=7),
        values.replace(7, np.nan),
        values.replace(7, np.inf),
    ):
        with pytest.raises(ValueError, match="P person IDs|P denominator"):
            _person_inputs(pd.Index(ids), YEAR, Pricing(YEAR, invalid), None, None)


def test_managed_rejects_invalid_b_inputs():
    ids = pd.Index([11, 22])
    pricing = Pricing(YEAR, pd.Series([2, 2], index=ids))
    tests = pd.DataFrame(False, index=ids, columns=MONTHS)
    tests.loc[11, "2030-03"] = True
    inputs = _person_inputs(ids, YEAR, pricing, tests.iloc[::-1, ::-1], 3)
    for month in MONTHS:
        np.testing.assert_array_equal(
            inputs["msp_direct_test_in_b", month], [month == "2030-03", False]
        )
    for invalid in (
        tests.drop(22),
        tests.rename(index={22: 11}),
        tests.drop(columns=MONTHS[0]),
        tests.rename(columns={MONTHS[0]: "2029-01"}),
        tests.rename(columns={MONTHS[0]: MONTHS[1]}),
        tests.astype("boolean").mask(tests.index.to_series() == 11, axis=0),
        tests.astype(int),
    ):
        with pytest.raises(ValueError, match="B "):
            _person_inputs(ids, YEAR, pricing, invalid, 3)


def test_managed_requires_exact_dependencies_and_one_build():
    pricing = Pricing(YEAR, pd.Series([2], index=[11]))
    for arm in ("B", "N", "R100", "R"):
        with pytest.raises(ValueError, match="P pricing"), managed_arm(arm):
            pytest.fail("accepted missing P")
    with (
        pytest.raises(ValueError, match="P pricing"),
        managed_arm("P", pricing=pricing),
    ):
        pytest.fail("accepted unexpected P")
    with (
        pytest.raises(ValueError, match="B tests"),
        managed_arm("R", pricing=pricing, seed=1),
    ):
        pytest.fail("accepted missing B")
    with pytest.raises(RuntimeError, match="did not build"), managed_arm("P"):
        pass


def rule_households(arm):
    def single(state, name, age, income=0, **extra):
        person = dict(age=age, social_security_retirement=income, **extra)
        return state, {name: person}, ()

    people = situation(
        [
            single("TX", "under", 64),
            single("TX", "senior", 65, 21_000),
            single("TX", "disabled", 54, 14_000, meets_ssi_disability_criteria=True),
            single("CA", "loses", 70, 24_000),
            single("MO", "blind", 70, is_blind=True),
            single("IL", "below", 70, 21_200),
            single("IL", "above", 70, 21_300),
            single("TX", "single", 70, 100_000),
            single("TX", "overlap", 70, 10_000),
            (
                "TX",
                {
                    i: {"age": 70, "social_security_retirement": 50_000}
                    for i in ("first", "second")
                },
                [("first", "second")],
            ),
            (
                "CA",
                {"older": {"age": 66}, "younger": {"age": 64}},
                [("older", "younger")],
            ),
            (
                "TX",
                {"adult": {"age": 45}, "spouse": {"age": 44}, "parent": {"age": 80}},
                [("adult", "spouse")],
            ),
            # Two unmarried people in one SPM unit. Each is a marital unit of one.
            ("TX", {"roommate": {"age": 70}, "other": {"age": 71}}, ()),
        ],
        years=(2029, YEAR),
    )
    # Same SPM unit, separate tax and marital units for the unmarried parent.
    people["tax_units"]["adult"]["members"].remove("parent")
    people["tax_units"]["parent"] = {"members": ["parent"]}
    for name in ("below", "above"):
        people["people"][name]["ssi"] = dict.fromkeys(MONTHS, 1)
        people["people"][name]["medicaid_medically_needy_medical_expenses"] = {YEAR: 0}
    one, two = lines()
    factor = 1.97 if arm in ("N", "R100", "R") else 1
    couple = 1.63 if arm in ("R100", "R") else factor
    # Vary MSP income in isolation. Gross income keeps the first three
    # people off Medicaid and the fourth eligible for it.
    for name in ("first", "second", "single", "overlap"):
        line = two * couple if name in ("first", "second") else one * factor
        people["people"][name]["msp_countable_income"] = boundary_incomes(line)
    return people


def lines(year=YEAR):
    p = system.parameters(str(year)).gov.hhs.fpg
    single = p.first_person.CONTIGUOUS_US
    return single, single + p.additional_person.CONTIGUOUS_US


def boundary_incomes(annual):
    # The model stores annual FPG and monthly countable income as float32.
    # Match the precision of each step so the middle case is exact.
    monthly = np.float32(annual) / 12
    return dict(
        zip(
            MONTHS,
            (
                float(monthly * rate + delta)
                for rate in (1.0, 1.2, 1.35)
                for delta in (-0.01, 0, 0.01)
            ),
        )
    )


def before_start(sim):
    variables = [
        LIMIT,
        "msp_fpg",
        "msp_part_a_premium_coverage",
        "msp_part_b_premium_coverage",
        "medicare_part_a_premium",
        "medicare_part_b_premium",
        "msp_cost",
    ]
    results = {v: sim.calculate(v, 2029).copy() for v in variables}
    for m in range(1, 13):
        month = f"2029-{m:02d}"
        results["msp_category", month] = category_names(sim, month)
        results["snap_standard_deduction", month] = sim.calculate(
            "snap_standard_deduction", month
        ).copy()
    return results


@pytest.fixture(
    scope="module",
    params=["P", "B", "N", "R100", "R"],
    ids=["original_P", "original_B", "original_N", "matched_R100", "matched_R"],
)
def rules(request):
    arm = request.param
    inputs = rule_households(arm)
    if arm == "R":
        baseline = Simulation(situation=inputs, reform=arm_reform("B"))
        tests = {m: baseline.calculate("msp_direct_test", m).copy() for m in MONTHS}
        del baseline
        gc.collect()
    sim = Simulation(situation=inputs, reform=arm_reform(arm))
    if arm == "R":
        sim.set_input("msp_draw", 2029, np.full(len(inputs["people"]), 0.99))
        sim.set_input("msp_draw", YEAR, np.zeros(len(inputs["people"])))
        for m, values in tests.items():
            sim.set_input("msp_direct_test_in_b", m, values)
    yield arm, sim
    del sim
    gc.collect()


def named(sim, variable, period=YEAR):
    entity = sim.tax_benefit_system.variables[variable].entity.key
    return dict(
        zip(sim.populations[entity].ids, sim.calculate(variable, period), strict=True)
    )


class TestRules:
    def test_arm_variables_and_2029(self, rules):
        arm, sim = rules
        assert arm_reform("P") is None
        extras = {"msp_direct_test_in_b", "msp_draw", "msp_entrant_declines"}
        expected = {"msp_direct_test"} if arm in ("B", "R100", "R") else set()
        if arm == "R":
            expected |= extras
        assert (
            sim.tax_benefit_system.variables.keys() - system.variables.keys()
            == expected
        )
        if arm == "P":
            assert sim.baseline is None
            return
        # The constructor gives each reform a current-law copy of exactly
        # these households. Check every month against that plain system.
        plain = sim.baseline
        assert "msp_direct_test" not in plain.tax_benefit_system.variables
        pre_policy = before_start(plain)
        for name, values in before_start(sim).items():
            np.testing.assert_array_equal(values, pre_policy[name], err_msg=str(name))

    def test_senior_limits_and_pathways(self, rules):
        arm, sim = rules
        senior = arm in ("B", "R100", "R")
        factor = 1.97 if arm in ("N", "R100", "R") else 1
        one, two = (v * factor for v in lines())
        p = system.parameters(str(YEAR)).gov
        income = p.hhs.medicaid.eligibility.categories.senior_or_disabled.income
        limits = named(sim, LIMIT)
        for person in ("under", "disabled"):
            assert limits[person] == pytest.approx(income.limit.individual.TX * one)
        assert named(sim, "is_ssi_disabled")["disabled"]
        assert limits["senior"] == pytest.approx((1.20 if senior else 0.75) * one)
        assert limits["loses"] == pytest.approx((1.20 if senior else 1.38) * one)
        assert limits["older"] == pytest.approx((1.20 if senior else 1.38) * two)
        assert limits["younger"] == pytest.approx(income.limit.couple.CA * two)
        mo = p.states.mo.dss.mhabd.income_limit.blind
        blind = 1.20 * one if senior else 12 * np.ceil(mo * one / 12)
        assert limits["blind"] == pytest.approx(blind)

        countable = named(sim, COUNTABLE)
        assert countable["senior"] == 21_000 - 12 * income.disregard.individual.TX
        assert countable["loses"] == 24_000 - 12 * income.disregard.individual.CA
        qualifies = named(sim, OPTIONAL)
        assert bool(qualifies["senior"]) == (arm != "P")
        assert bool(qualifies["loses"]) == (arm != "B")
        assert bool(qualifies["disabled"]) == (factor > 1)

    def test_209b_ssi_after_illinois_disregard(self, rules):
        arm, sim = rules
        # IL disregards $25/month. $20,900 and $21,000 straddle 120% in B.
        countable = named(sim, COUNTABLE)
        assert [countable["below"], countable["above"]] == [20_900, 21_000]
        assert 20_900 < 1.20 * lines()[0] < 21_000
        eligible = named(sim, "is_209b_ssi_recipient_for_medicaid")
        assert bool(eligible["below"]) == (arm != "P")
        assert bool(eligible["above"]) == (arm in ("N", "R100", "R"))

    def test_spm_couple_line_includes_unmarried_parent(self, rules):
        arm, sim = rules
        one, two = lines()
        factor = 1.97 if arm in ("N", "R100", "R") else 1
        couple = 1.63 if arm in ("R100", "R") else factor
        amounts = named(sim, "msp_fpg")
        assert amounts["senior"] == pytest.approx(one * factor)
        for name in ("adult", "spouse", "parent"):
            assert amounts[name] == pytest.approx(two * couple)
        # The parent's Medicaid limit still uses a one-person marital unit.
        share = 1.20 if arm in ("B", "R100", "R") else 0.75
        for name in ("parent", "roommate", "other"):
            assert named(sim, LIMIT)[name] == pytest.approx(one * factor * share)

    def test_snap_october_start(self, rules):
        arm, sim = rules
        for month in ("2030-09", "2030-10"):
            std = system.parameters(month).gov.usda.snap.income.deductions.standard
            expected = getattr(std.CONTIGUOUS_US, "2")
            if month == "2030-10" and arm in ("N", "R100", "R"):
                new = 0.0831 * 1.97 * lines()[1] / 12
                assert new > expected
                expected = new
            assert named(sim, "snap_unit_size", month)["first"] == 2
            assert named(sim, "snap_standard_deduction", month)[
                "first"
            ] == pytest.approx(expected)

    def test_msp_boundaries(self, rules):
        arm, sim = rules
        # Under, at and over 100%, 120%, 135% respectively.
        categories = ("QMB", "QMB", "SLMB", "SLMB", "QI", "QI", "QI", "NONE", "NONE")
        assert named(sim, "is_medicaid_eligible")["overlap"]
        for month, expected in zip(MONTHS, categories):
            actual = dict(
                zip(sim.populations["person"].ids, category_names(sim, month))
            )
            for person in ("first", "second", "single", "overlap"):
                excluded = person == "overlap" and expected == "QI"
                assert actual[person] == ("NONE" if excluded else expected), (
                    person,
                    month,
                )
                if arm in ("B", "R100", "R"):
                    direct = named(sim, "msp_direct_test", month)
                    assert bool(direct[person]) == (expected != "NONE")
