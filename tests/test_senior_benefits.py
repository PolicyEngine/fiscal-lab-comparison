"""Run-year benefit amounts on a fabricated 2024 file."""

from functools import partial

import numpy as np
import pandas as pd
import pytest

from fiscal_lab_comparison.senior_benefits import senior_benefits

RET = "social_security_retirement"
DIS = "social_security_disability"
SUR = "social_security_survivors"
DEP = "social_security_dependents"
BENEFITS = [RET, DIS, SUR, DEP]
GROWTH = {DEP: 1.25, SUR: 1.5, DIS: 1.125, RET: 2.0}
MULTIPLIERS = {RET: 1, DIS: 2, SUR: 3, DEP: 4}
project = partial(senior_benefits, multipliers=MULTIPLIERS, min_survey_rows=1)
CHANNEL = "person_support_channel"
NUMERIC = ["age", "SS_VAL", "RESNSS1", "RESNSS2", "weight", *BENEFITS]


@pytest.fixture
def people():
    # The ASEC multipliers are 1, 2, 3 and 4. The first row is $2 high,
    # so using the mean or replacing ASEC amounts would change the result.
    columns = ["id", *NUMERIC]
    asec = pd.DataFrame(
        [
            # ID, age, survey, reasons, weight, RET, DIS, SUR, DEP
            ("r", 40, 100, 1, 0, 1, 102, 0, 0, 0),
            ("d", 70, 100, 2, 0, 1, 0, 200, 0, 0),
            ("s3", 50, 100, 3, 0, 1, 0, 0, 300, 0),
            ("p4", 25, 100, 4, 0, 1, 0, 0, 0, 400),
            ("s5", 67, 100, 0, 5, 2, 0, 0, 300, 0),
            ("p6", 67, 100, 6, 0, 2, 0, 0, 0, 400),
            ("p7", 46, 100, 0, 7, 3, 0, 0, 0, 400),
            ("d61", 61, 100, 8, 0, 2, 0, 200, 0, 0),
            ("r62", 62, 100, 8, 0, 2, 100, 0, 0, 0),
            ("r71", 40, 100, 7, 1, 3, 100, 0, 0, 0),
            ("d25", 70, 100, 2, 5, 3, 0, 200, 0, 0),
            ("s45", 50, 100, 4, 5, 3, 0, 0, 300, 0),
            ("no_survey", 70, 0, 0, 0, 1, 98, 0, 0, 0),
        ],
        columns=columns,
    )
    detail = pd.DataFrame(
        [
            ("zero_r", 62, 350, 8, 0, 2, 0, 0, 0, 0),
            ("zero_d", 61, 200, 8, 0, 3, 0, 0, 0, 0),
            ("zero_s", 50, 100, 4, 5, 3, 0, 0, 0, 0),
            ("zero_p", 50, 900, 0, 6, 2, 0, 0, 0, 0),
            ("over", 70, 100, 2, 0, 2, 0, 1150, 0, 0),
            ("wrong", 50, 100, 3, 0, 3, 550, 0, 0, 0),
            ("prediction", 70, 0, 1, 0, 1, 500, 0, 0, 0),
        ],
        columns=columns,
    )
    asec[CHANNEL] = "asec"
    detail[CHANNEL] = "puf_tax_detail"
    people = pd.concat([asec, detail]).set_index("id")
    people["person_id"] = 1000 + np.arange(len(people))
    return people.astype({c: float for c in NUMERIC})


@pytest.mark.parametrize("dtype", [int, float])
def test_restores_and_grows_each_benefit(people, dtype):
    people = people.astype({name: dtype for name in NUMERIC})
    original = people.copy()
    growth = GROWTH.copy()
    expected = people[BENEFITS].astype(float)
    expected.loc["zero_r"] = [350, 0, 0, 0]
    expected.loc["zero_d"] = [0, 400, 0, 0]
    expected.loc["zero_s"] = [0, 0, 300, 0]
    expected.loc["zero_p"] = [0, 0, 0, 3600]
    expected.loc["over"] = [0, 200, 0, 0]
    expected.loc["wrong"] = [0, 0, 300, 0]
    # Weighted totals go from (2850, 3500, 1800, 2400) to (1900, 2800, 3600, 9600).
    expected *= [1.5, 1.25, 0.5, 0.25]
    expected *= [2, 1.125, 1.5, 1.25]
    expected.index = pd.Index(people["person_id"])
    result = project(people, growth)
    pd.testing.assert_frame_equal(result, expected, check_exact=True)
    pd.testing.assert_frame_equal(people, original)
    assert growth == GROWTH


@pytest.mark.parametrize("reason", [8, 9, 0, -1])
def test_unclassified_reasons_use_age(people, reason):
    people.loc[["zero_r", "zero_d"], ["RESNSS1", "RESNSS2"]] = reason
    result = project(people, GROWTH)
    # The two reporters are 62 and 61 respectively.
    assert result.loc[people.at["zero_r", "person_id"], RET] > 0
    assert result.loc[people.at["zero_d", "person_id"], DIS] > 0


@pytest.mark.parametrize("name", BENEFITS)
def test_multiplier_off_by_one_in_fourth_place(people, name):
    wrong = {**MULTIPLIERS, name: MULTIPLIERS[name] + 0.0001}
    with pytest.raises(ValueError, match=f"multiplier for {name}"):
        project(people, GROWTH, multipliers=wrong)


def test_rounded_multiplier_keeps_full_median(people):
    people.loc["r62", RET] = 100.004
    rounded = {**MULTIPLIERS, RET: 1.00005}
    result = project(people, GROWTH, multipliers=rounded)
    pd.testing.assert_frame_equal(result, project(people, GROWTH), check_exact=True)
    # Growth and the weighted-total adjustment cancel against an unchanged row.
    restored = result.loc[people.at["zero_r", "person_id"], RET]
    reference = result.loc[people.at["r71", "person_id"], RET]
    assert restored / reference == pytest.approx(350 * 1.00004 / 100, rel=1e-12)


def test_default_multipliers_and_minimum_survey_rows(people):
    survey = people.loc[["r", "d", "s3", "p4"]].copy()
    survey["SS_VAL"] = 10_000
    survey[BENEFITS] = np.diag([11_262, 10_627, 17_112, 6_111])
    survey = pd.concat([survey] * 100, ignore_index=True)
    survey["person_id"] = 1000 + survey.index
    pd.testing.assert_frame_equal(
        senior_benefits(survey, GROWTH),
        survey.set_index("person_id")[BENEFITS] * [2, 1.125, 1.5, 1.25],
    )
    # Still 100 dependents reporters but only 99 from the survey.
    survey.loc[3, CHANNEL] = "puf_tax_detail"
    with pytest.raises(ValueError, match=f"{DEP} has 99 ASEC survey rows"):
        senior_benefits(survey, GROWTH)


@pytest.mark.parametrize("minimum", [0, -1, 1.5, True])
def test_invalid_minimum(people, minimum):
    with pytest.raises(ValueError, match="min_survey_rows"):
        project(people, GROWTH, min_survey_rows=minimum)


def test_weighted_totals_and_order(people):
    growth = dict.fromkeys(BENEFITS, 1)
    result = project(people, growth)
    keyed = people.set_index("person_id")
    weights = keyed["weight"]
    pd.testing.assert_series_equal(weights @ result, weights @ keyed[BENEFITS])
    shuffled = people.sample(frac=1, random_state=7)
    pd.testing.assert_frame_equal(
        project(shuffled, growth), result.loc[shuffled["person_id"]], check_exact=True
    )


@pytest.mark.parametrize("dtype", [int, float])
def test_benefits_follow_person_id_after_index_reset(people, dtype):
    people["person_id"] = people["person_id"].astype(dtype)
    expected = project(people, GROWTH)
    shuffled = people.sample(frac=1, random_state=11).reset_index(drop=True)
    result = project(shuffled, GROWTH)
    pd.testing.assert_index_equal(result.index, pd.Index(shuffled["person_id"]))
    pd.testing.assert_frame_equal(result.sort_index(), expected.sort_index())


def test_asec_only(people):
    asec = people.loc[people[CHANNEL] == "asec"]
    pd.testing.assert_frame_equal(
        project(asec, GROWTH),
        asec.set_index("person_id")[BENEFITS] * [2, 1.125, 1.5, 1.25],
    )


def test_multiplier_required_only_for_restoration(people):
    people = people.drop(["d", "d61", "d25"])
    with pytest.raises(ValueError):
        project(people, GROWTH)
    people.loc[["over", "zero_d"], "SS_VAL"] = 0
    result = project(people, GROWTH)
    assert result.loc[people.at["over", "person_id"], DIS] == 1150 * GROWTH[DIS]


@pytest.mark.parametrize(
    "column, value", [(RET, 102.0001), (DEP, 2.01), ("RESNSS1", 3)]
)
def test_asec_must_reproduce_all_four_columns(people, column, value):
    people.loc["r", column] = value
    with pytest.raises(ValueError):
        project(people, GROWTH)


@pytest.mark.parametrize("stage", ["before", "after"])
def test_zero_weighted_total(people, stage):
    if stage == "before":
        people.loc[["p4", "p6", "p7"], "weight"] = 0
    else:
        people.loc[["d", "d61", "d25"], "weight"] = 0
        people.loc[["over", "zero_d"], "RESNSS1"] = 1
    with pytest.raises(ValueError):
        project(people, GROWTH)


@pytest.mark.parametrize("person_id", [None, 1001, np.inf, True, 1.5, "42"])
def test_invalid_ids(people, person_id):
    # 1001 duplicates the ID of "d". Keep bool and string values uncoerced.
    people["person_id"] = people["person_id"].astype(object)
    people.at["r", "person_id"] = person_id
    with pytest.raises(ValueError):
        project(people, GROWTH)


@pytest.mark.parametrize("column", ["person_id", CHANNEL, *NUMERIC])
def test_missing_column(people, column):
    with pytest.raises(ValueError):
        project(people.drop(columns=column), GROWTH)


def test_duplicate_column(people):
    with pytest.raises(ValueError):
        project(pd.concat([people, people[[RET]]], axis=1), GROWTH)


@pytest.mark.parametrize("channel", ["other", None])
def test_invalid_channel_even_without_survey_amount(people, channel):
    people.loc["prediction", CHANNEL] = channel
    with pytest.raises(ValueError):
        project(people, GROWTH)


@pytest.mark.parametrize("column", NUMERIC)
@pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
def test_nonfinite_numbers(people, column, value):
    people.loc["prediction", column] = value
    with pytest.raises(ValueError):
        project(people, GROWTH)


@pytest.mark.parametrize("column", ["weight", "SS_VAL", *BENEFITS])
def test_negative_values(people, column):
    people.loc["over", column] = -1
    with pytest.raises(ValueError):
        project(people, GROWTH)


@pytest.mark.parametrize(
    "growth",
    [
        {RET: 1, DIS: 1, SUR: 1},
        {**GROWTH, "extra": 1},
        *[{**GROWTH, DEP: x} for x in (0, -1, np.nan, np.inf, -np.inf, True, "1")],
    ],
)
def test_invalid_growth(people, growth):
    with pytest.raises(ValueError):
        project(people, growth)


def test_overflow_in_totals_or_growth(people):
    with np.errstate(over="ignore"):
        with pytest.raises(ValueError):
            project(people, {**GROWTH, DEP: 1e308})
        people.loc["prediction", "weight"] = 1e308
        with pytest.raises(ValueError):
            project(people, GROWTH)
