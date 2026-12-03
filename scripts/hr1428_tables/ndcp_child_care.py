"""Build county and state child care price tables for H.R. 1428 component (III).

Source: U.S. Department of Labor, Women's Bureau, National Database of Childcare
Prices (NDCP), county file 2008-2022 (``NDCP2022.xlsx``), documented in the
NDCP Technical Report (September 2024), Appendix C.

For each county, the script keeps the latest ``STUDYYEAR`` with a non-missing
center-based infant median (``MCINFANT``) and takes the six aggregated weekly,
full-time median prices from that year:

- center-based: ``MCINFANT`` (0-23 months), ``MCTODDLER`` (24-35),
  ``MCPRESCHOOL`` (36-54)
- family child care (home-based): ``MFCCINFANT``, ``MFCCTODDLER``,
  ``MFCCPRESCHOOL``

County prices stay in weekly nominal dollars of each county's study year.
Missing values stay empty. For the state table, each state's county rows are
first normalized by BLS CPI-U annual averages (``policyengine_us``
``gov.bls.cpi.cpi_u``) to the state's modal study year, then aggregated by
unweighted median across counties so mixed study years are never combined in
nominal dollars.

Usage:
    python -I ndcp_child_care.py --xlsx NDCP2022.xlsx \
        --out-county ndcp_child_care_by_county.csv \
        --out-state ndcp_child_care_by_state.csv \
        [--microcosm-h5 MICROCOSM_US_2024.h5]

The script stops if the xlsx sha256 differs from the logged download. The
optional ``--microcosm-h5`` reads only the ``county_fips`` column of the
``household`` table and prints how many distinct Microcosm counties (and
unweighted household records) the county table matches. The script writes and
prints aggregates only.
"""

from __future__ import annotations

import argparse
import hashlib
from importlib import resources
from pathlib import Path

import openpyxl
import pandas as pd

# sha256 of NDCP2022.xlsx as logged at download
# (https://www.dol.gov/sites/dolgov/files/WB/NDCP2022.xlsx, 2026-12-01).
EXPECTED_SHA256 = "6722a36474118c1ef3ec0313e610a476c57a880a35f380cb8599841a8d4cce62"

KEY_COLUMNS = ["STATE_ABBREVIATION", "COUNTY_FIPS_CODE", "STUDYYEAR"]

# Output name -> NDCP column, as spelled in NDCP2022.xlsx (upper case there;
# Appendix C spells them MCInfant, MCToddler, ...).
PRICE_COLUMNS = {
    "center_infant_weekly": "MCINFANT",
    "center_toddler_weekly": "MCTODDLER",
    "center_preschool_weekly": "MCPRESCHOOL",
    "home_infant_weekly": "MFCCINFANT",
    "home_toddler_weekly": "MFCCTODDLER",
    "home_preschool_weekly": "MFCCPRESCHOOL",
}

# Aggregation-method flags (Appendix C: 1 = matched all band values,
# 2 = mode of the bands, 3 = highest mode when several).
AGG_FLAG_COLUMNS = {
    "center_infant_weekly": "MCInfant_flag",
    "center_toddler_weekly": "MCToddler_flag",
    "center_preschool_weekly": "MCPreschool_flag",
    "home_infant_weekly": "MFCCInfant_flag",
    "home_toddler_weekly": "MFCCToddler_flag",
    "home_preschool_weekly": "MFCCPreschool_flag",
}

# Six-month bands behind each aggregated group, and their five-digit
# imputation summaries (digit 1 age group, 2 weekly conversion, 3 statewide to
# county, 4 50th/75th percentile, 5 years between study cycles).
BANDS = {
    "infant": ["Bto5", "6to11", "12to17", "18to23"],
    "toddler": ["24to29", "30to35"],
    "preschool": ["36to41", "42to47", "48to53"],
}
IMPUTATION_DIGITS = {
    1: "imputed from a different age group",
    2: "converted to weekly price mode",
    3: "county prices imputed from statewide data",
    4: "50th/75th percentile imputed",
    5: "imputed for years between study cycles",
}


def imputation_columns() -> dict[str, list[str]]:
    out = {}
    for name in PRICE_COLUMNS:
        setting, group, _ = name.split("_")
        prefix = "iMC" if setting == "center" else "iMFCC"
        out[name] = [f"{prefix}{band}" for band in BANDS[group]]
    return out


IMPUTATION_COLUMNS = imputation_columns()

COUNTY_OUTPUT_COLUMNS = [
    "county_fips",
    "state",
    "study_year",
    *PRICE_COLUMNS,
]
STATE_OUTPUT_COLUMNS = ["state", "study_year", *PRICE_COLUMNS]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def pe_county_codes() -> set[str]:
    """County FIPS codes in PE's packaged list (policyengine_us 2.2.2)."""
    res = resources.files("policyengine_us.data").joinpath(
        "county_fips_2020.csv.gz"
    )
    with res.open("rb") as handle:
        pe = pd.read_csv(handle, compression="gzip", dtype={"county_fips": str})
    return set(pe["county_fips"].str.zfill(5))


def read_ndcp(xlsx: Path) -> pd.DataFrame:
    """Read the needed columns from the single county sheet."""
    wanted = (
        KEY_COLUMNS
        + list(PRICE_COLUMNS.values())
        + list(AGG_FLAG_COLUMNS.values())
        + sorted({c for cols in IMPUTATION_COLUMNS.values() for c in cols})
    )
    workbook = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    try:
        if len(workbook.worksheets) != 1:
            raise ValueError(
                f"expected one sheet, found {workbook.sheetnames}"
            )
        rows = workbook.worksheets[0].iter_rows(values_only=True)
        header = list(next(rows))
        missing = [c for c in wanted if c not in header]
        if missing:
            raise KeyError(f"columns not found in {xlsx.name}: {missing}")
        index = [header.index(c) for c in wanted]
        data = [[row[i] for i in index] for row in rows]
    finally:
        workbook.close()
    frame = pd.DataFrame(data, columns=wanted)
    frame = frame.dropna(subset=["COUNTY_FIPS_CODE", "STUDYYEAR"], how="all")
    for column in PRICE_COLUMNS.values():
        frame[column] = pd.to_numeric(frame[column], errors="raise")
    frame["STUDYYEAR"] = frame["STUDYYEAR"].astype(int)
    frame["county_fips"] = (
        frame["COUNTY_FIPS_CODE"].astype(int).astype(str).str.zfill(5)
    )
    flag_columns = list(AGG_FLAG_COLUMNS.values()) + sorted(
        {c for cols in IMPUTATION_COLUMNS.values() for c in cols}
    )
    for column in flag_columns:
        frame[column] = frame[column].fillna("").astype(str).str.strip()
    if frame.duplicated(["county_fips", "STUDYYEAR"]).any():
        raise ValueError("duplicate county-year rows in NDCP file")
    return frame


def latest_rows(frame: pd.DataFrame) -> pd.DataFrame:
    """One row per county: the latest study year with MCINFANT present."""
    has_infant = frame[frame["MCINFANT"].notna()]
    latest = (
        has_infant.sort_values(["county_fips", "STUDYYEAR"])
        .groupby("county_fips", as_index=False)
        .tail(1)
        .sort_values("county_fips")
        .reset_index(drop=True)
    )
    return latest


def county_table(latest: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "county_fips": latest["county_fips"],
            "state": latest["STATE_ABBREVIATION"],
            "study_year": latest["STUDYYEAR"].astype(int),
        }
    )
    for name, column in PRICE_COLUMNS.items():
        out[name] = latest[column]
    if out["county_fips"].duplicated().any():
        raise ValueError("duplicate county_fips in county table")
    if out["state"].ne(latest["STATE_ABBREVIATION"]).any():
        raise ValueError("state mismatch")
    return out[COUNTY_OUTPUT_COLUMNS]


def modal_year(years: pd.Series) -> int:
    """Most common study year; ties go to the latest year."""
    counts = years.value_counts()
    top = counts[counts == counts.max()].index
    return int(max(top))


def cpi_u_annual(years: set[int]) -> dict[int, float]:
    """Annual CPI-U averages matching ``hr1428_line.reform.cpi_u_annual``:
    ``gov.hhs.uprating`` from 2022, and the 12-month average of
    ``gov.bls.cpi.cpi_u`` for earlier years."""
    from policyengine_us import CountryTaxBenefitSystem

    params = CountryTaxBenefitSystem().parameters
    out: dict[int, float] = {}
    for y in sorted(years):
        if y >= 2022:
            out[y] = float(params(f"{y}-01-01").gov.hhs.uprating)
        else:
            months = [float(params(f"{y}-{m:02d}-01").gov.bls.cpi.cpi_u) for m in range(1, 13)]
            out[y] = sum(months) / len(months)
    return out


def state_table(county: pd.DataFrame, cpi: dict[int, float] | None = None) -> pd.DataFrame:
    if cpi is None:
        cpi = cpi_u_annual(set(county["study_year"].astype(int).unique()))
    rows = []
    for state, group in county.groupby("state", sort=True):
        target_year = modal_year(group["study_year"])
        target_cpi = cpi[target_year]
        factors = group["study_year"].astype(int).map(lambda y: target_cpi / cpi[y])
        normalized = group[list(PRICE_COLUMNS)].mul(factors, axis=0)
        medians = normalized.median().round(3)
        rows.append({"state": state, "study_year": target_year, **medians.to_dict()})
    out = pd.DataFrame(rows)
    return out[STATE_OUTPUT_COLUMNS]


def summarize(frame: pd.DataFrame, latest: pd.DataFrame, county: pd.DataFrame,
              state: pd.DataFrame) -> list[str]:
    lines = []
    all_fips = frame["county_fips"].nunique()
    lines.append(
        f"NDCP rows: {len(frame)}; distinct county_fips: {all_fips}; "
        f"study years {frame['STUDYYEAR'].min()}-{frame['STUDYYEAR'].max()}"
    )
    lines.append(
        f"Counties with MCINFANT in some year (county table rows): "
        f"{len(county)}; counties never priced: {all_fips - len(county)}"
    )
    never = (
        frame.groupby(["STATE_ABBREVIATION", "county_fips"])["MCINFANT"]
        .apply(lambda s: s.notna().any())
    )
    never = never[~never].reset_index().groupby("STATE_ABBREVIATION").size()
    lines.append(
        "Never-priced counties by state: "
        + ", ".join(f"{k} {v}" for k, v in never.items())
    )
    years = county["study_year"].value_counts().sort_index()
    lines.append(
        "study_year distribution: "
        + ", ".join(f"{y}: {n}" for y, n in years.items())
    )
    lines.append(
        "States in state table: "
        f"{len(state)}; modal study_year counts: "
        + ", ".join(
            f"{y}: {n}"
            for y, n in state["study_year"].value_counts().sort_index().items()
        )
    )
    lines.append("Non-missing counts and national medians (unweighted, "
                 "across county rows, weekly dollars of each study year):")
    for name in PRICE_COLUMNS:
        values = county[name].dropna()
        lines.append(
            f"  {name}: n={len(values)}, median={values.median():.2f}, "
            f"p25={values.quantile(0.25):.2f}, p75={values.quantile(0.75):.2f}"
        )
    lines.append("Aggregation-method flags on selected rows "
                 "(1 all bands equal, 2 mode, 3 highest mode, blank missing):")
    for name, flag in AGG_FLAG_COLUMNS.items():
        counts = latest[flag].replace("", "blank").value_counts().sort_index()
        lines.append(
            f"  {flag}: " + ", ".join(f"{k}: {v}" for k, v in counts.items())
        )
    lines.append("Five-digit imputation summaries on selected rows (a group "
                 "counts as imputed when any of its six-month bands has a '1' "
                 "in that digit; rows with a price only):")
    for name, columns in IMPUTATION_COLUMNS.items():
        priced = latest[latest[PRICE_COLUMNS[name]].notna()]
        codes = priced[columns]
        valid = codes.apply(lambda s: s.str.fullmatch(r"[01]{5}")).any(axis=1)
        any_digit = codes.apply(
            lambda s: s.str.fullmatch(r"[01]{5}") & s.str.contains("1")
        ).any(axis=1)
        beyond_conversion = codes.apply(
            lambda s: s.str.fullmatch(r"[01]{5}")
            & (s.str[0] + s.str[2:]).str.contains("1")
        ).any(axis=1)
        parts = [
            f"{len(priced)} priced",
            f"{int(valid.sum())} with codes",
            f"{int(any_digit.sum())} any digit",
            f"{int(beyond_conversion.sum())} any digit other than 2",
        ]
        for digit, label in IMPUTATION_DIGITS.items():
            hit = codes.apply(
                lambda s, d=digit: s.str.fullmatch(r"[01]{5}")
                & (s.str[d - 1] == "1")
            ).any(axis=1)
            parts.append(f"d{digit} {label}: {int(hit.sum())}")
        lines.append(f"  {name} ({', '.join(columns)}): " + "; ".join(parts))
    pe_codes = pe_county_codes()
    not_in_pe = county.loc[~county["county_fips"].isin(pe_codes), "county_fips"]
    lines.append(
        f"County table codes in PE's county_fips_2020 list: "
        f"{len(county) - len(not_in_pe)} of {len(county)}; not in it: "
        + (", ".join(not_in_pe) if len(not_in_pe) else "none")
    )
    ct = county[county["county_fips"].str.startswith("09")]
    lines.append(
        "Connecticut county_fips in table: "
        + ", ".join(ct["county_fips"])
        + f" (study_year {sorted(ct['study_year'].unique().tolist())})"
    )
    return lines


def microcosm_coverage(h5: Path, county: pd.DataFrame) -> list[str]:
    fips = pd.read_hdf(h5, "household", columns=["county_fips"])["county_fips"]
    households = fips.dropna().astype(str).str.strip().str.zfill(5)
    codes = pd.Series(households.unique())
    table = county.set_index("county_fips")
    hh_matched = households.isin(table.index)
    hh_unmatched_by_state = (
        households[~hh_matched].str[:2].value_counts().sort_index()
    )
    matched = codes[codes.isin(table.index)]
    with_home = matched[
        table.loc[matched, "home_infant_weekly"].notna().to_numpy()
    ]
    unmatched = codes[~codes.isin(table.index)]
    by_state = unmatched.str[:2].value_counts().sort_index()
    ct = codes[codes.str.startswith("09")]
    lines = [
        f"Microcosm distinct county_fips: {len(codes)}; matched to county "
        f"table: {len(matched)}; unmatched: {len(unmatched)}",
        f"Matched with home_infant_weekly present: {len(with_home)}",
        f"Microcosm household records (unweighted): {len(fips)}; with a "
        f"matched county: {int(hh_matched.sum())} "
        f"({hh_matched.mean():.2%}); missing county_fips: "
        f"{int(fips.isna().sum())}",
        "Unmatched household records by state FIPS prefix: "
        + ", ".join(f"{k}: {v}" for k, v in hh_unmatched_by_state.items()),
        "Unmatched Microcosm counties by state FIPS prefix: "
        + ", ".join(f"{k}: {v}" for k, v in by_state.items()),
        f"Microcosm Connecticut codes: {', '.join(sorted(ct))}; matched "
        f"{int(ct.isin(table.index).sum())} of {len(ct)}",
    ]
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--xlsx", type=Path, required=True)
    parser.add_argument("--out-county", type=Path, required=True)
    parser.add_argument("--out-state", type=Path, required=True)
    parser.add_argument("--microcosm-h5", type=Path, default=None)
    args = parser.parse_args()

    digest = sha256(args.xlsx)
    print(f"xlsx sha256 {digest}")
    if digest != EXPECTED_SHA256:
        raise SystemExit("xlsx sha256 differs from the logged download")
    frame = read_ndcp(args.xlsx)
    latest = latest_rows(frame)
    county = county_table(latest)
    state = state_table(county)

    args.out_county.parent.mkdir(parents=True, exist_ok=True)
    args.out_state.parent.mkdir(parents=True, exist_ok=True)
    county.to_csv(args.out_county, index=False, float_format="%.2f")
    state.to_csv(args.out_state, index=False, float_format="%.3f")

    for line in summarize(frame, latest, county, state):
        print(line)
    if args.microcosm_h5 is not None:
        for line in microcosm_coverage(args.microcosm_h5, county):
            print(line)


if __name__ == "__main__":
    main()
