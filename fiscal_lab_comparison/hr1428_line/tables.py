"""Derived public-data tables behind the H.R. 1428 household line.

The CSVs in ``data/`` are aggregates built by ``scripts/hr1428_tables/*.py``
from public federal files (provenance in ``docs/hr1428_sources/``):

- ``ce_fcti_by_size.csv``: BLS Consumer Expenditure Survey, 83 percent of the
  mean of the 47th-53rd percentile band of food, clothing, telephone and
  internet spending, by household size 1-8 (clause (C)(i)(I)).
- ``ndcp_child_care_by_county.csv`` / ``ndcp_child_care_by_state.csv``: DOL
  National Database of Childcare Prices, weekly full-time medians
  (clause (C)(i)(III)).
- ``meps_median_oop.csv``: AHRQ MEPS-HC median non-premium out-of-pocket
  costs by coverage (clauses (C)(i)(IV)-(VI)).
- ``ma_pd_min_premium_by_county.csv`` / ``ma_pd_min_premium_by_state.csv``:
  CMS landscape, lowest monthly premium of a Medicare Advantage plan with drug
  coverage (clause (C)(i)(VI)).

Tests replace them with small hand-built tables through ``use_tables``.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).resolve().parent / "data"

CHILD_CARE_PRICES = (
    "center_infant_weekly",
    "center_toddler_weekly",
    "center_preschool_weekly",
    "home_infant_weekly",
    "home_toddler_weekly",
    "home_preschool_weekly",
)
MEPS_CATEGORIES = ("esi", "marketplace", "medicare_advantage")


@dataclass(frozen=True)
class Tables:
    # Household size 1-8 -> annual dollars in ce_price_year dollars.
    ce_fcti: dict[int, float]
    ce_price_year: int
    # Index: 5-character county FIPS. Columns: study_year plus CHILD_CARE_PRICES.
    child_care_county: pd.DataFrame
    # Index: 2-letter state. Same columns.
    child_care_state: pd.DataFrame
    # MEPS_CATEGORIES -> annual median non-premium out-of-pocket dollars.
    meps_oop: dict[str, float]
    meps_price_year: int
    # Index: county FIPS (or state) -> lowest monthly MA-PD premium.
    ma_pd_county: pd.Series
    ma_pd_state: pd.Series
    ma_pd_plan_year: int
    # Derived from child_care_county (any value passed is replaced): the
    # median county price in the most common study year, for States with no
    # NDCP prices at all (Indiana, New Mexico).
    child_care_national: pd.Series | None = field(default=None, compare=False)

    def __post_init__(self):
        missing = [n for n in range(1, 9) if n not in self.ce_fcti]
        if missing:
            raise ValueError(f"ce_fcti lacks household sizes {missing}")
        for frame in (self.child_care_county, self.child_care_state):
            absent = [c for c in ("study_year", *CHILD_CARE_PRICES) if c not in frame.columns]
            if absent:
                raise ValueError(f"child care table lacks {absent}")
        absent = [c for c in MEPS_CATEGORIES if c not in self.meps_oop]
        if absent:
            raise ValueError(f"meps_oop lacks {absent}")
        object.__setattr__(self, "child_care_national", national_child_care(self.child_care_county))


def national_child_care(county: pd.DataFrame) -> pd.Series:
    year = int(county["study_year"].mode().iloc[0])
    latest = county[county["study_year"] == year]
    return pd.Series({"study_year": year, **latest[list(CHILD_CARE_PRICES)].median().to_dict()})


def _single(series: pd.Series, name: str) -> int:
    values = series.dropna().unique()
    if len(values) != 1:
        raise ValueError(f"{name}: expected one value, found {list(values)}")
    return int(values[0])


def load_tables(data_dir: Path = DATA_DIR) -> Tables:
    ce = pd.read_csv(data_dir / "ce_fcti_by_size.csv")
    cc_county = pd.read_csv(
        data_dir / "ndcp_child_care_by_county.csv", dtype={"county_fips": str}
    )
    cc_county["county_fips"] = cc_county["county_fips"].str.zfill(5)
    cc_state = pd.read_csv(data_dir / "ndcp_child_care_by_state.csv")
    meps = pd.read_csv(data_dir / "meps_median_oop.csv")
    ma_county = pd.read_csv(
        data_dir / "ma_pd_min_premium_by_county.csv", dtype={"county_fips": str}
    )
    ma_county["county_fips"] = ma_county["county_fips"].str.zfill(5)
    ma_state = pd.read_csv(data_dir / "ma_pd_min_premium_by_state.csv")
    return Tables(
        ce_fcti={int(r.size): float(r.annual_fcti_83pct) for r in ce.itertuples()},
        ce_price_year=_single(ce["price_year"], "ce price_year"),
        child_care_county=cc_county.set_index("county_fips"),
        child_care_state=cc_state.set_index("state"),
        meps_oop={r.category: float(r.median_annual_oop) for r in meps.itertuples()},
        meps_price_year=_single(meps["price_year"], "meps price_year"),
        ma_pd_county=ma_county.set_index("county_fips")["min_monthly_premium"].astype(float),
        ma_pd_state=ma_state.set_index("state")["median_county_min_monthly_premium"].astype(float),
        ma_pd_plan_year=_single(
            pd.concat([ma_county["plan_year"], ma_state["plan_year"]]), "ma_pd plan_year"
        ),
    )


_active: Tables | None = None


def get_tables() -> Tables:
    global _active
    if _active is None:
        _active = load_tables()
    return _active


@contextmanager
def use_tables(tables: Tables):
    """Run with ``tables`` in place of the committed CSVs (tests)."""
    global _active
    previous = _active
    _active = tables
    try:
        yield tables
    finally:
        _active = previous
