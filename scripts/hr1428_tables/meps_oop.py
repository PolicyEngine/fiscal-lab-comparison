"""Median non-premium out-of-pocket (OOP) health costs by coverage, MEPS-HC.

Builds the table behind H.R. 1428 (Poverty Line Act of 2025) components
(C)(i)(IV)-(VI): "the median non-premium out-of-pocket costs" for members
enrolled in employer-sponsored plans (IV), in the (V) plan and in the (VI)
Medicare Advantage plan, "based on the Household Component of the Medical
Expenditure Panel Survey".

Source: AHRQ, Medical Expenditure Panel Survey Household Component (MEPS-HC),
Full-Year Consolidated files HC-256 (2024), HC-251 (2023) and HC-243 (2022),
Stata format. MEPS data may be used for statistical reporting and analysis
only; this script writes aggregates only (no person-level rows).

Method (see docs/hr1428_sources/meps.md):
- Read only the needed columns with pandas.read_stata; keep PERWTyyF > 0.
- Coverage on 12/31 of the data year:
    esi                 PRIEUyy == 1 (any age)
    marketplace         PRSTXyy == 1 and MCREVyy != 1
    medicare_advantage  MCRPHOyy == 1
- Pool 2022-2024; convert each year's TOTSLFyy to 2024 dollars with the
  policyengine_us parameter calibration.gov.hhs.cms.moop_per_capita at
  January 1 of each year (ratio to 2024).
- Weighted median = smallest x whose cumulative weight share is >= 0.5,
  using PERWTyyF; zeros included unless stated.

Usage:
    python -I meps_oop.py --raw-dir RAW --extract-dir EXTRACT --out CSV
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

PRICE_YEAR = 2024

# Data year -> (zip name, member name, sha256 from raw/download.log).
FILES = {
    2024: (
        "h256dta.zip",
        "h256.dta",
        "81a14caebc57fe3eb71b0e47bea7c113091d756e09c4c1b95c74e309da78aca5",
    ),
    2023: (
        "h251dta.zip",
        "h251.dta",
        "82e321f4b372043154355de3257758a89728873b171ef2d12f5efff01fb7c0b1",
    ),
    2022: (
        "h243dta.zip",
        "h243.dta",
        "7fc534de09eff5fd81facb74d61511d322ebe8bc45af7b75441204fcaf9fb454",
    ),
}

# Generic name -> (Stata name template, expected variable-label prefix).
VARIABLES = {
    "totslf": ("TOTSLF{yy}", "TOTAL AMT PAID BY SELF/FAMILY {yy}"),
    "perwt": ("PERWT{yy}F", "FINAL PERSON WEIGHT, 20{yy}"),
    "age": ("AGE{yy}X", "AGE AS OF 12/31/{yy}"),
    "prieu": ("PRIEU{yy}", "COV BY EMPL/UNION GRP INS - 12/31/{yy}"),
    "prstx": ("PRSTX{yy}", "PRIV EXCHANGE INSURANCE ON 12/31/{yy}"),
    "mcrpho": (
        "MCRPHO{yy}",
        "COV BY MEDICARE MANAGED CARE/MEDICARE ADVANTAGE - 12/31/{yy}",
    ),
    "mcrev": ("MCREV{yy}", "EVER HAVE MEDICARE DURING 20{yy}"),
    # Sensitivity checks only.
    "mcrpdx": ("MCRPD{yy}X", "COV BY MCARE PMED BENEFIT-12/31/{yy}"),
    "pring": ("PRING{yy}", "COV BY NON-GROUP INS - 12/31/{yy}"),
    "inscov": ("INSCOV{yy}", "HEALTH INSURANCE COVERAGE INDICATOR 20{yy}"),
}

# Generic name -> expected prefix of the value label for code 1.
CODE_ONE_LABELS = {
    "prieu": "1 YES",
    "prstx": "1 YES",
    "mcrev": "1 YES",
    "pring": "1 YES",
    "mcrpho": "1 COVERED BY MEDICARE-MANAGED CARE",
    "mcrpdx": "1 COVERED BY MEDICARE PMED BENEFIT",
    "inscov": "1 ANY PRIVATE",
}

CATEGORIES = ("esi", "marketplace", "medicare_advantage")

CSV_COLUMNS = [
    "category",
    "median_annual_oop",
    "median_if_positive",
    "mean_annual_oop",
    "share_zero",
    "unweighted_n",
    "weighted_persons_millions",
    "median_2022_own",
    "median_2023_own",
    "median_2024_own",
    "price_year",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def crc32(path: Path) -> int:
    value = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            value = zlib.crc32(chunk, value)
    return value & 0xFFFFFFFF


def extract(raw_dir: Path, extract_dir: Path) -> dict[int, Path]:
    """Verify each zip's sha256 and extract its single .dta member.

    The extract folder must be new or hold only the expected .dta files; an
    existing .dta is reused only when its size and CRC-32 match the zip.
    """
    expected_members = {member for _, member, _ in FILES.values()}
    if extract_dir.exists():
        unexpected = sorted(
            p.name for p in extract_dir.iterdir() if p.name not in expected_members
        )
        if unexpected:
            sys.exit(f"{extract_dir} holds unexpected files: {unexpected}")
    else:
        extract_dir.mkdir(parents=True)

    paths = {}
    for year, (zip_name, member, expected_sha) in FILES.items():
        zip_path = raw_dir / zip_name
        actual_sha = sha256(zip_path)
        if actual_sha != expected_sha:
            sys.exit(f"sha256 mismatch for {zip_path}: {actual_sha}")
        with zipfile.ZipFile(zip_path) as archive:
            infos = archive.infolist()
            if [info.filename for info in infos] != [member]:
                sys.exit(f"{zip_path} members {[i.filename for i in infos]}")
            info = infos[0]
            target = extract_dir / member
            if target.exists():
                if target.stat().st_size != info.file_size or crc32(
                    target
                ) != info.CRC:
                    sys.exit(f"{target} does not match {zip_path}")
            else:
                with archive.open(info) as src, target.open("wb") as dst:
                    for chunk in iter(lambda: src.read(1 << 20), b""):
                        dst.write(chunk)
                if crc32(target) != info.CRC:
                    sys.exit(f"CRC mismatch after extracting {target}")
        paths[year] = target
    return paths


def moop_factors() -> dict[int, float]:
    """Ratio of the 2024 CMS per-capita OOP projection to each year's."""
    from policyengine_us.system import system

    param = system.parameters.calibration.gov.hhs.cms.moop_per_capita
    base = param(f"{PRICE_YEAR}-01-01")
    return {year: base / param(f"{year}-01-01") for year in FILES}


def load_year(path: Path, year: int) -> pd.DataFrame:
    yy = f"{year % 100:02d}"
    names = {generic: tpl.format(yy=yy) for generic, (tpl, _) in VARIABLES.items()}
    reader = pd.io.stata.StataReader(path)
    with reader:
        var_labels = reader.variable_labels()
        value_labels = reader.value_labels()
        label_names = dict(zip(reader._varlist, reader._lbllist))
    for generic, (_, label_tpl) in VARIABLES.items():
        stata_name = names[generic]
        label = var_labels.get(stata_name)
        if label is None or not label.startswith(label_tpl.format(yy=yy)):
            sys.exit(f"{path.name}: {stata_name} label {label!r}")
        if generic in CODE_ONE_LABELS:
            labels = value_labels.get(label_names.get(stata_name), {})
            code_one = labels.get(1, "")
            if not code_one.startswith(CODE_ONE_LABELS[generic]):
                sys.exit(f"{path.name}: {stata_name} code 1 = {code_one!r}")
    frame = pd.read_stata(
        path, columns=list(names.values()), convert_categoricals=False
    )
    frame = frame.rename(columns={v: k for k, v in names.items()})
    frame = frame[frame["perwt"] > 0].copy()
    if frame["totslf"].isna().any() or (frame["totslf"] < 0).any():
        sys.exit(f"{path.name}: TOTSLF{yy} has missing or negative values")
    frame["year"] = year
    return frame


def weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    """Smallest x whose cumulative weight share is >= 0.5."""
    order = np.argsort(values, kind="mergesort")
    sorted_values = values[order]
    cumulative = np.cumsum(weights[order])
    index = np.searchsorted(cumulative, 0.5 * cumulative[-1], side="left")
    return float(sorted_values[index])


def summarize(frame: pd.DataFrame, n_years: int) -> dict:
    real = frame["oop_real"].to_numpy(dtype=float)
    weight = frame["perwt"].to_numpy(dtype=float)
    positive = real > 0
    row = {
        "median_annual_oop": weighted_median(real, weight),
        "median_if_positive": weighted_median(real[positive], weight[positive]),
        "mean_annual_oop": float(np.average(real, weights=weight)),
        "share_zero": float(weight[~positive].sum() / weight.sum()),
        "unweighted_n": int(len(frame)),
        # Pooled weights divided by the number of years: average annual persons.
        "weighted_persons_millions": float(weight.sum() / n_years / 1e6),
    }
    for year in sorted(FILES):
        one = frame[frame["year"] == year]
        row[f"median_{year}_own"] = weighted_median(
            one["totslf"].to_numpy(dtype=float), one["perwt"].to_numpy(dtype=float)
        )
    row["share_age_65_plus"] = float(
        weight[frame["age"].to_numpy() >= 65].sum() / weight.sum()
    )
    return row


def masks(frame: pd.DataFrame) -> dict[str, pd.Series]:
    no_medicare = frame["mcrev"] != 1
    return {
        "esi": frame["prieu"] == 1,
        "marketplace": (frame["prstx"] == 1) & no_medicare,
        "medicare_advantage": frame["mcrpho"] == 1,
        # Sensitivity checks (printed, not written to the CSV).
        "esi_age_under_65": (frame["prieu"] == 1) & frame["age"].between(0, 64),
        "esi_no_medicare": (frame["prieu"] == 1) & no_medicare,
        "marketplace_incl_medicare": frame["prstx"] == 1,
        "nongroup_no_medicare": (frame["pring"] == 1) & no_medicare,
        "medicare_advantage_part_d": (frame["mcrpho"] == 1) & (frame["mcrpdx"] == 1),
        "medicare_not_managed_care": frame["mcrpho"] == 2,
        "inscov_any_private": frame["inscov"] == 1,
        "all_persons": pd.Series(True, index=frame.index),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--extract-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    paths = extract(args.raw_dir, args.extract_dir)
    factors = moop_factors()
    frames = []
    for year, path in paths.items():
        frame = load_year(path, year)
        frame["oop_real"] = frame["totslf"] * factors[year]
        frames.append(frame)
    pooled = pd.concat(frames, ignore_index=True)

    rows = {}
    for name, mask in masks(pooled).items():
        rows[name] = {"category": name, **summarize(pooled[mask], len(FILES))}
        rows[name]["price_year"] = PRICE_YEAR

    table = pd.DataFrame([rows[name] for name in CATEGORIES])[CSV_COLUMNS]
    money = [
        "median_annual_oop",
        "median_if_positive",
        "mean_annual_oop",
        "median_2022_own",
        "median_2023_own",
        "median_2024_own",
    ]
    table[money] = table[money].round(2)
    table["share_zero"] = table["share_zero"].round(4)
    table["weighted_persons_millions"] = table["weighted_persons_millions"].round(3)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(args.out, index=False)

    print("Factors to 2024 dollars:", {y: round(f, 6) for y, f in factors.items()})
    print(f"Wrote {args.out}")
    report = pd.DataFrame(rows.values()).set_index("category")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(report.round(4).to_string())


if __name__ == "__main__":
    main()
