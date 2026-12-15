"""Restore survey Social Security amounts and project each benefit separately."""

from collections.abc import Mapping
from math import isfinite
from numbers import Integral, Real
from types import MappingProxyType

import numpy as np
import pandas as pd

SURVEY_MULTIPLIERS = MappingProxyType(
    {
        "social_security_retirement": 1.1262,
        "social_security_disability": 1.0627,
        "social_security_survivors": 1.7112,
        "social_security_dependents": 0.6111,
    }
)
SOCIAL_SECURITY_BENEFITS = tuple(SURVEY_MULTIPLIERS)


def _numbers(frame):
    if any(dtype.kind not in "iuf" for dtype in frame.dtypes):
        raise ValueError("Expected numeric columns")
    values = frame.to_numpy(dtype=float, na_value=np.nan)
    if not np.isfinite(values).all():
        raise ValueError("All numeric inputs must be finite")
    return values


def _check_benefits(benefits):
    if (
        not isinstance(benefits, pd.DataFrame)
        or not benefits.columns.is_unique
        or set(benefits.columns) != set(SOCIAL_SECURITY_BENEFITS)
    ):
        raise ValueError("Expected exactly the four Social Security benefit columns")
    ids = benefits.index
    if ids.hasnans or not ids.is_unique or ids.isin([np.inf, -np.inf]).any():
        raise ValueError("Benefits need unique, nonmissing person IDs")
    if (_numbers(benefits) < 0).any():
        raise ValueError("Benefits must be nonnegative")


def _valid_person_id(value):
    if isinstance(value, (float, np.floating)):
        return value.is_integer()
    return isinstance(value, Integral) and not isinstance(value, bool)


def senior_benefits(
    people: pd.DataFrame,
    growth: Mapping[str, float],
    *,
    multipliers: Mapping[str, float] = SURVEY_MULTIPLIERS,
    min_survey_rows: int = 100,
) -> pd.DataFrame:
    """Build run-year benefits keyed by person_id from the whole 2024 file.

    Sample only afterwards.
    """
    names = SOCIAL_SECURITY_BENEFITS
    if (
        not isinstance(growth, (Mapping, pd.Series))
        or len(growth) != len(names)
        or set(growth.keys()) != set(names)
    ):
        raise ValueError("Growth must cover exactly the four Social Security benefits")
    rates = [growth[name] for name in names]
    if any(
        not isinstance(rate, Real)
        or isinstance(rate, bool)
        or not isfinite(rate)
        or rate <= 0
        for rate in rates
    ):
        raise ValueError("Growth factors must be finite and positive")
    if (
        not isinstance(min_survey_rows, Integral)
        or isinstance(min_survey_rows, bool)
        or min_survey_rows < 1
    ):
        raise ValueError("min_survey_rows must be a positive integer")

    survey = ["age", "SS_VAL", "weight", "RESNSS1", "RESNSS2"]
    required = {*survey, "person_id", "person_support_channel", *names}
    if not people.columns.is_unique or not required.issubset(people.columns):
        raise ValueError("Missing or duplicate 2024 input columns")
    ids = pd.Index(people["person_id"], name="person_id")
    if not all(_valid_person_id(value) for value in ids):
        raise ValueError("person_id must contain integers or integer-valued floats")
    benefits = people.loc[:, names].set_axis(ids)
    _check_benefits(benefits)
    amounts = benefits.to_numpy(dtype=float, copy=True)
    age, reported, weight, first, second = _numbers(people[survey]).T
    if (reported < 0).any() or (weight < 0).any():
        raise ValueError("SS_VAL and weight must be nonnegative")
    channel = people["person_support_channel"]
    if not channel.isin(["asec", "puf_tax_detail"]).all():
        raise ValueError("Unknown person_support_channel")
    asec = (channel == "asec").to_numpy(dtype=bool)

    # Priority is by benefit type across both reasons, in column order.
    codes = ((1,), (2,), (3, 5), (4, 6, 7))
    kind = np.select(
        [np.isin(first, group) | np.isin(second, group) for group in codes],
        np.arange(len(names)),
        default=np.where(age >= 62, 0, 1),
    )
    before = weight @ amounts
    for i, name in enumerate(names):
        recipients = (reported > 0) & (kind == i)
        if not recipients.any():
            continue
        reference = recipients & asec
        count = reference.sum()
        if count < min_survey_rows:
            raise ValueError(
                f"{name} has {count} ASEC survey rows, expected at least {min_survey_rows}"
            )
        multiplier = np.median(amounts[reference, i] / reported[reference])
        # The spec rounds to four places. Keep the full median for restoration.
        target = multipliers.get(name)
        if (
            not isinstance(target, Real)
            or isinstance(target, bool)
            or not isfinite(target)
            or not target - 0.00005 <= multiplier <= target + 0.00005
        ):
            raise ValueError(
                f"ASEC multiplier for {name} is {multiplier}, expected {target}"
            )
        expected = np.zeros((count, len(names)))
        expected[:, i] = reported[reference] * multiplier
        if not np.allclose(amounts[reference], expected, atol=2, rtol=0):
            raise ValueError(f"Survey rule does not reproduce ASEC amounts for {name}")

        restore = recipients & ~asec
        amounts[restore] = 0
        amounts[restore, i] = reported[restore] * multiplier

    after = weight @ amounts
    totals = np.array([before, after])
    if not np.isfinite(totals).all() or (totals <= 0).any():
        raise ValueError("Each weighted total must be finite and positive")
    amounts *= before / after
    amounts *= np.asarray(rates, dtype=float)
    if not np.isfinite(amounts).all():
        raise ValueError("Run-year Social Security amounts must be finite")
    return pd.DataFrame(amounts, index=ids, columns=names)
