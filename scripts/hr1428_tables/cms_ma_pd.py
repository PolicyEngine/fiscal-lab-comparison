"""Lowest MA-PD monthly premium by county from the CMS landscape file.

H.R. 1428 component (C)(i)(VI) prices "the lowest cost Medicare Advantage
plan available that provides prescription drug coverage". This script reads
the CMS Medicare Advantage / Part D landscape file (CY2027, 202611 refresh),
keeps non-SNP Medicare Advantage plans with Part D, and writes per county the
lowest "Monthly Consolidated Premium (Part C + D)" and the number of
qualifying plan-segments, plus a state summary. Individual plan-segment IDs
are omitted so the committed CSV holds county aggregates only.

The landscape file carries county NAMES only (no FIPS or SSA code), so the
script maps (state, county name) to 5-digit FIPS with policyengine_us's own
county list (policyengine_us/data/county_fips_2020.csv.gz, the file
policyengine_us.tools.geography.county_helpers.load_county_fips_dataset
falls back to). CMS public domain; outputs hold aggregates and published plan
premiums only.

Run:
  .venv/bin/python -I scripts/hr1428_tables/cms_ma_pd.py \
    --zip <raw>/cy2027-landscape-202611.zip \
    --extract-dir <raw>/extracted \
    --out-county fiscal_lab_comparison/hr1428_line/data/ma_pd_min_premium_by_county.csv \
    --out-state fiscal_lab_comparison/hr1428_line/data/ma_pd_min_premium_by_state.csv
Optional --microcosm-h5 <MICROCOSM_US_2024.h5> prints county coverage counts
(reads only the household county_fips column).
"""

from __future__ import annotations

import argparse
import hashlib
import re
import unicodedata
import zipfile
from importlib import resources
from pathlib import Path, PurePosixPath

import pandas as pd

CSV_MEMBER = "CY2027_Landscape_202611/CY2027_Landscape_202611.csv"
README_MEMBER = "CY2027_Landscape_202611/CY2027_Landscape_ReadMe_20261101.txt"
EXPECTED_SHA256 = "0b479aa3babb21d7ed1136c4e354d9451fb45ddb0cc89d60d2dc8d8dd210f62f"

COL_YEAR = "Contract Year"
COL_CATEGORY = "Contract Category Type"
COL_STATE = "State Territory Abbreviation"
COL_COUNTY = "County Name"
COL_PLAN = "Contract Plan Segment ID"
COL_ORG_TYPE = "Organization Type"
COL_PLAN_TYPE = "Plan Type"
COL_SNP = "Special Needs Plan (SNP) Indicator"
COL_PART_D = "Part D Coverage Indicator"
COL_SANCTIONED = "Sanctioned Plan"
COL_PREMIUM = "Monthly Consolidated Premium (Part C + D)"
COL_PART_C = "Part C Premium"
COL_PART_D_TOTAL = "Part D Total Premium"

COUNTY_COLUMNS = [
    "county_fips",
    "state",
    "county_name",
    "plan_year",
    "min_monthly_premium",
    "n_ma_pd_plans",
]
STATE_COLUMNS = [
    "state",
    "plan_year",
    "median_county_min_monthly_premium",
    "n_counties",
]

# Longest first, so "City and Borough" goes before "Borough".
PE_SUFFIXES = [
    " City and Borough",
    " Census Area",
    " Municipality",
    " Municipio",
    " Borough",
    " Parish",
    " County",
    " Island",
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def extract(zip_path: Path, extract_dir: Path) -> Path:
    """Extract the CSV and README into a new empty folder, or reuse a
    previous extraction after checking sizes and CRCs against the zip."""
    with zipfile.ZipFile(zip_path) as zf:
        members = {i.filename: i for i in zf.infolist()}
        for name in (CSV_MEMBER, README_MEMBER):
            p = PurePosixPath(name)
            if name not in members or p.is_absolute() or ".." in p.parts:
                raise SystemExit(f"unexpected zip layout: {name}")
        existing = list(extract_dir.iterdir()) if extract_dir.is_dir() else []
        if not existing:
            extract_dir.mkdir(parents=True, exist_ok=True)
            for name in (CSV_MEMBER, README_MEMBER):
                zf.extract(members[name], extract_dir)
        for name in (CSV_MEMBER, README_MEMBER):
            out = extract_dir / name
            info = members[name]
            if not out.is_file() or out.stat().st_size != info.file_size:
                raise SystemExit(f"{out} missing or differs from the zip member")
            crc = 0
            with out.open("rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    crc = zipfile.crc32(block, crc)
            if crc & 0xFFFFFFFF != info.CRC:
                raise SystemExit(f"{out} CRC differs from the zip member")
    return extract_dir / CSV_MEMBER


def money(s: pd.Series) -> pd.Series:
    cleaned = s.str.replace(r"[$,\s]", "", regex=True)
    out = pd.to_numeric(cleaned, errors="coerce")
    bad = s[out.isna()]
    if len(bad):
        raise SystemExit(f"non-numeric premiums: {bad.value_counts().head().to_dict()}")
    return out


def pe_key(name: str) -> str:
    """Key for a PE county name: drop one type suffix (County, Parish,
    Borough, Census Area, City and Borough, Municipality, Municipio, Island),
    then normalize as name_key does. CMS names carry no such suffix, so
    only the PE side is stripped ("Rock Island" in CMS stays whole)."""
    s = name.strip()
    for suffix in PE_SUFFIXES:
        if s.endswith(suffix):
            s = s[: -len(suffix)]
            break
    return name_key(s)


def name_key(name: str) -> str:
    """Normalize a county name for matching within a state.

    Drops accents, maps "Saint"/"Sainte" to "st"/"ste", then drops all
    punctuation, spaces and case, so "DeBaca" = "De Baca", "LaSalle" =
    "La Salle", "Dona Ana" = "Doña Ana", "St. Mary's" = "St Marys". "City"
    is kept, so "Fairfax City" (51600) stays apart from "Fairfax" (51059)
    and "Charles City" (51036) keeps its own name.
    """
    s = unicodedata.normalize("NFKD", name)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).strip()
    s = s.lower()
    s = re.sub(r"\bsaint\b", "st", s)
    s = re.sub(r"\bsainte\b", "ste", s)
    return re.sub(r"[^a-z0-9]", "", s)


def load_pe_counties() -> pd.DataFrame:
    # Same packaged file load_county_fips_dataset() falls back to; read it
    # directly so a stray ./data/county_fips_2020.csv.gz cannot shadow it.
    res = resources.files("policyengine_us.data").joinpath("county_fips_2020.csv.gz")
    with res.open("rb") as f:
        pe = pd.read_csv(f, compression="gzip", dtype={"county_fips": str}, encoding="utf-8")
    pe = pe[["state", "county_name", "county_fips"]].copy()
    pe["key"] = pe["county_name"].map(pe_key)
    dup = pe.duplicated(["state", "key"], keep=False)
    if dup.any():
        raise SystemExit(f"PE county keys collide:\n{pe[dup]}")
    return pe


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--zip", required=True, type=Path)
    ap.add_argument("--extract-dir", required=True, type=Path)
    ap.add_argument("--out-county", required=True, type=Path)
    ap.add_argument("--out-state", required=True, type=Path)
    ap.add_argument("--microcosm-h5", type=Path, default=None)
    args = ap.parse_args()

    digest = sha256(args.zip)
    print(f"zip sha256 {digest}")
    if digest != EXPECTED_SHA256:
        raise SystemExit("zip sha256 differs from the logged download")
    csv_path = extract(args.zip, args.extract_dir)

    raw = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    print(f"landscape rows {len(raw):,}")
    years = raw[COL_YEAR].unique().tolist()
    if len(years) != 1:
        raise SystemExit(f"expected one contract year, got {years}")
    plan_year = int(years[0])

    # Medicare Advantage with Part D, not SNP, not 1876 Cost, not PDP. In the
    # CY2027 file these filters select exactly Contract Category Type "MA-PD"
    # (checked below). MSA plans sit in category "MA" with Part D "No", so
    # they drop; PFFS plans with Part D stay.
    keep = (
        raw[COL_CATEGORY].isin(["MA", "MA-PD"])
        & raw[COL_PART_D].eq("Yes")
        & raw[COL_SNP].eq("No")
        & raw[COL_ORG_TYPE].ne("1876 Cost")
        & raw[COL_SANCTIONED].eq("No")
    )
    if not keep.equals(raw[COL_CATEGORY].eq("MA-PD")):
        raise SystemExit("filter no longer equals Contract Category Type == 'MA-PD'")
    ma = raw.loc[keep].copy()
    print(f"kept MA-PD rows {len(ma):,}; plan types {ma[COL_PLAN_TYPE].value_counts().to_dict()}")
    if (ma[COL_COUNTY] == "All Counties").any():
        raise SystemExit("MA-PD rows with 'All Counties' need handling")
    if ma.duplicated([COL_STATE, COL_COUNTY, COL_PLAN]).any():
        raise SystemExit("duplicate plan-segment rows within a county")

    ma["premium"] = money(ma[COL_PREMIUM])
    gap = (money(ma[COL_PART_C]) + money(ma[COL_PART_D_TOTAL]) - ma["premium"]).abs().max()
    if gap > 0.005:
        raise SystemExit(f"consolidated premium != Part C + Part D total (max gap {gap})")

    # County FIPS.
    pe = load_pe_counties()
    ma["key"] = ma[COL_COUNTY].map(name_key)
    ma = ma.merge(
        pe.rename(columns={"state": COL_STATE}),
        on=[COL_STATE, "key"],
        how="left",
        validate="many_to_one",
    )
    unmatched = ma.loc[ma["county_fips"].isna(), [COL_STATE, COL_COUNTY]].drop_duplicates()
    if len(unmatched):
        raise SystemExit(f"unmatched CMS counties:\n{unmatched.to_string()}")

    # Per county: minimum premium and plan-segment count (no plan-segment ID
    # written to the committed CSV, keeping it aggregate-only).
    ma = ma.sort_values(["county_fips", "premium", COL_PLAN])
    g = ma.groupby("county_fips", sort=True)
    first_rows = g.first()
    county = first_rows[[COL_STATE, "county_name", "premium"]].rename(
        columns={COL_STATE: "state", "premium": "min_monthly_premium"}
    )
    county["n_ma_pd_plans"] = g[COL_PLAN].nunique()
    county["plan_year"] = plan_year
    county = county.reset_index()[COUNTY_COLUMNS]
    county["min_monthly_premium"] = county["min_monthly_premium"].round(2)
    n_cms_counties = len(ma[[COL_STATE, COL_COUNTY]].drop_duplicates())
    if n_cms_counties != len(county):
        raise SystemExit(f"{n_cms_counties} CMS county names map to {len(county)} FIPS codes")
    at_min = ma["premium"].eq(ma.groupby("county_fips")["premium"].transform("min"))
    n_at_min = ma.loc[at_min].groupby("county_fips")[COL_PLAN].nunique()
    capped = ma.loc[ma[COL_PLAN].isin(first_rows[COL_PLAN])].drop_duplicates(COL_PLAN)

    state = (
        county.groupby("state", sort=True)
        .agg(
            median_county_min_monthly_premium=("min_monthly_premium", "median"),
            n_counties=("county_fips", "size"),
        )
        .reset_index()
    )
    state["plan_year"] = plan_year
    state = state[STATE_COLUMNS]
    state["median_county_min_monthly_premium"] = state["median_county_min_monthly_premium"].round(2)

    args.out_county.parent.mkdir(parents=True, exist_ok=True)
    args.out_state.parent.mkdir(parents=True, exist_ok=True)
    county.to_csv(args.out_county, index=False, float_format="%.2f")
    state.to_csv(args.out_state, index=False, float_format="%.2f")
    print(f"wrote {args.out_county} ({len(county):,} counties)")
    print(f"wrote {args.out_state} ({len(state):,} states)")

    # Summary (aggregates only).
    m = county["min_monthly_premium"]
    print(f"counties with a $0 minimum: {(m == 0).sum():,} of {len(m):,} ({(m == 0).mean():.1%})")
    print("county minimum distribution (unweighted):")
    print(m.describe(percentiles=[0.1, 0.25, 0.5, 0.75, 0.9, 0.95, 0.99]).round(2).to_string())
    bins = [-0.01, 0, 10, 25, 50, 100, 1000]
    print(pd.cut(m, bins).value_counts().sort_index().to_string())
    print("plan-segments per county:")
    print(county["n_ma_pd_plans"].describe().round(1).to_string())
    print(
        f"counties where >1 plan-segment ties at the minimum: {int((n_at_min > 1).sum()):,}; "
        f"counties with exactly 1 qualifying plan-segment: {int((county['n_ma_pd_plans'] == 1).sum()):,}"
    )
    print(
        f"distinct first-at-minimum plan-segments: {first_rows[COL_PLAN].nunique():,}; of those with an "
        "accepted enrollment capacity limit: "
        f"{int(capped['Enrollment Capacity Limit Accepted'].eq('Yes').sum())}"
    )
    print(
        f"counties with a $0 minimum by state (share): "
        f"{county.assign(z=m.eq(0)).groupby('state')['z'].mean().round(2).to_dict()}"
    )
    states_none = sorted(set(pe["state"]) - set(county["state"]))
    print(f"PE states/territories with no MA-PD county: {states_none}")
    pe_50dc = pe[~pe["state"].isin(["PR", "AS", "GU", "MP", "VI", "UM"])]
    missing = pe_50dc[~pe_50dc["county_fips"].isin(county["county_fips"])]
    print(f"50-state+DC PE counties with no MA-PD plan: {len(missing)} of {len(pe_50dc)}")
    print(missing.groupby("state").size().to_string())
    if len(missing) <= 60:
        print(missing[["county_fips", "state", "county_name"]].to_string(index=False))

    # Sensitivity: counties whose minimum would fall if SNPs or 1876 Cost
    # plans with Part D were allowed.
    for label, extra_mask in {
        "SNP with Part D": raw[COL_SNP].eq("Yes") & raw[COL_PART_D].eq("Yes"),
        "1876 Cost with Part D": raw[COL_ORG_TYPE].eq("1876 Cost") & raw[COL_PART_D].eq("Yes"),
    }.items():
        extra = raw.loc[extra_mask].copy()
        extra = extra[extra[COL_COUNTY] != "All Counties"]
        extra["premium"] = pd.to_numeric(
            extra[COL_PREMIUM].str.replace(r"[$,\s]", "", regex=True), errors="coerce"
        )
        n_na = int(extra["premium"].isna().sum())
        extra = extra[extra["premium"].notna()]
        extra["key"] = extra[COL_COUNTY].map(name_key)
        extra = extra.merge(pe.rename(columns={"state": COL_STATE}), on=[COL_STATE, "key"], how="left")
        emin = extra.groupby("county_fips")["premium"].min()
        joined = county.set_index("county_fips")["min_monthly_premium"].to_frame().join(emin, how="outer")
        lower = joined["premium"] < joined["min_monthly_premium"]
        new = joined["min_monthly_premium"].isna() & joined["premium"].notna()
        print(
            f"sensitivity {label}: lower minimum in {int(lower.sum())} counties, "
            f"adds {int(new.sum())} counties with no MA-PD plan; "
            f"unmatched names {int(extra['county_fips'].isna().sum())} rows; "
            f"rows without a consolidated premium {n_na}"
        )

    if args.microcosm_h5 is not None:
        hh = pd.read_hdf(args.microcosm_h5, "household", columns=["county_fips"])
        fips = hh["county_fips"].astype(str).str.zfill(5)
        covered = fips.isin(county["county_fips"])
        uniq = pd.Series(fips.unique())
        print(
            f"Microcosm households {len(fips):,}; with a county value {int(covered.sum()):,} "
            f"({covered.mean():.2%}); unique counties {len(uniq):,}, covered "
            f"{int(uniq.isin(county['county_fips']).sum()):,}"
        )
        miss = fips[~covered]
        print("Microcosm households without a county value, by state FIPS:")
        print(miss.str[:2].value_counts().sort_index().to_string())
        print("Microcosm uncovered counties:", sorted(miss.unique().tolist()))


if __name__ == "__main__":
    main()
