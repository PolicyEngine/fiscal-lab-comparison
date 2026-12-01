# MEPS-HC median non-premium out-of-pocket costs

This note documents `fiscal_lab_comparison/hr1428_line/data/meps_median_oop.csv`, built by `scripts/hr1428_tables/meps_oop.py`. The table supplies the "median non-premium out-of-pocket costs" in H.R. 1428 (Poverty Line Act of 2025), section (C)(i), components (IV), (V) and (VI). The bill directs the Secretary to base each median on "the Household Component of the Medical Expenditure Panel Survey", "to the extent practicable".

## Sources

Agency for Healthcare Research and Quality (AHRQ), Medical Expenditure Panel Survey Household Component (MEPS-HC), Full-Year Consolidated (FYC) public-use files, Stata format:

| Data year | File | Zip | Bytes | sha256 (from `raw/download.log`, rechecked by the script) |
|---|---|---|---|---|
| 2024 | HC-256 | `h256dta.zip` (member `h256.dta`) | 5,793,875 | `81a14caebc57fe3eb71b0e47bea7c113091d756e09c4c1b95c74e309da78aca5` |
| 2023 | HC-251 | `h251dta.zip` (member `h251.dta`) | 4,770,908 | `82e321f4b372043154355de3257758a89728873b171ef2d12f5efff01fb7c0b1` |
| 2022 | HC-243 | `h243dta.zip` (member `h243.dta`) | 5,789,896 | `7fc534de09eff5fd81facb74d61511d322ebe8bc45af7b75441204fcaf9fb454` |

- Download URLs: `https://meps.ahrq.gov/mepsweb/data_files/pufs/h256/h256dta.zip` (and `h251`, `h243`), fetched 2026-12-01.
- Documentation: `https://meps.ahrq.gov/data_stats/download_data/pufs/h256/h256doc.shtml` (read 2026-12-01).
- Price adjustment: `policyengine_us` 2.2.2 parameter `calibration.gov.hhs.cms.moop_per_capita`, labelled "Per-capita MOOP" and sourced to CMS National Health Expenditure projections.

Please cite: Agency for Healthcare Research and Quality, Medical Expenditure Panel Survey, Household Component Full-Year Consolidated Data Files HC-243 (2022), HC-251 (2023) and HC-256 (2024), Rockville, MD.

## Data-use terms

MEPS files are free to download without registration, but use implies agreement to the statutory terms in each file's documentation (Public Health Service Act sections 308(d) and 903(c)). The terms say:

- "No one is to use the data in this dataset in any way except for statistical reporting and analysis."
- Users must not try to identify anyone, and "No one will attempt to link this dataset with individually identifiable records" outside the MEPS and NHIS exceptions.
- "The AHRQ requests that users cite AHRQ and the Medical Expenditure Panel Survey as the data source".

This repo holds only the aggregate table. The script reads the extracted `.dta` files from a folder outside the repo and writes no person-level rows. Attaching national medians to PolicyEngine households counts as statistical use, not record linkage (inferred).

## Variables

The script checks each variable label and the code-1 value label in every year's `.dta` file before reading; `yy` is the two-digit year (22, 23, 24).

| Variable | Label as stored | Use |
|---|---|---|
| `TOTSLFyy` | "TOTAL AMT PAID BY SELF/FAMILY yy" | Non-premium out-of-pocket cost |
| `PERWTyyF` | "FINAL PERSON WEIGHT, 20yy" | Weight; records with 0 dropped |
| `AGEyyX` | "AGE AS OF 12/31/yy (EDITED/IMPUTED)" | Age at 12/31 (sensitivity and description only); `AGE53X` ("AGE - R5/3 (EDITED/IMPUTED)") is a round age and is not used |
| `PRIEUyy` | "COV BY EMPL/UNION GRP INS - 12/31/yy" | `esi` (1 YES) |
| `PRSTXyy` | "PRIV EXCHANGE INSURANCE ON 12/31/yy" | `marketplace` (1 YES) |
| `MCREVyy` | "EVER HAVE MEDICARE DURING 20yy (ED)" | Excludes anyone with Medicare at any time in the year from `marketplace` |
| `MCRPHOyy` | "COV BY MEDICARE MANAGED CARE/MEDICARE ADVANTAGE - 12/31/yy" | `medicare_advantage` (code 1) |
| `MCRPDyyX` | "COV BY MCARE PMED BENEFIT-12/31/yy (ED)" | Sensitivity: Medicare Advantage with Part D |
| `PRINGyy` | "COV BY NON-GROUP INS - 12/31/yy" | Sensitivity: non-group private |
| `INSCOVyy` | "HEALTH INSURANCE COVERAGE INDICATOR 20yy" | Sensitivity: AHRQ's "Any private" group |

Value labels: `PRIEUyy`, `PRSTXyy`, `MCREVyy` and `PRINGyy` use -1 INAPPLICABLE, 1 YES, 2 NO. `MCRPHO24` uses -1 INAPPLICABLE, -15 CANNOT BE COMPUTED, "1 COVERED BY MEDICARE-MANAGED CARE", "2 COVERED BY MEDICARE- NOT MANAGED CARE" and "3 NOT COVERED BY MEDICARE". In 2022 and 2023, code 1 reads "1 COVERED BY MEDICARE-MANAGED CARE NOT ASC".

## Definitions from the AHRQ documentation (HC-256)

- Expenditures "are defined as the sum of direct payments for care provided during the year". Self/family payments include "any deductible, coinsurance, and copayment amounts not covered by other sources". MEPS does not count premiums as payments for care. AHRQ Statistical Briefs state that out-of-pocket amounts "do not include out-of-pocket payments made for health insurance premiums" (quoted from the project's data-source review; the premium sentence was not found in the parts of h256doc read here).
- `MCRPHOrr` measures "coverage by a Medicare managed care plan (or Medicare Advantage plan)". Code -15 marks people edited into Medicare who were never asked about managed care.
- Private-coverage sources "are available for coverage on the interview dates and on December 31, 2024". For people who left the household earlier, the values "represent coverage on the date that the person left the RU".
- `PRSTXrr` counts exchange coverage for people aged 65 or older only when they lack Medicare, and excludes Medicare supplemental coverage.

## Method

1. The script verifies each zip's sha256, requires the single expected member, and extracts it to `--extract-dir`, a folder outside the repo. If the `.dta` file is already there, its size and CRC-32 must match the zip.
2. It reads only the needed columns with `pandas.read_stata(columns=[...], convert_categoricals=False)` and keeps records with `PERWTyyF > 0` (18,683 in 2024, 18,463 in 2023, 21,747 in 2022).
3. It assigns categories from coverage on 12/31 of the data year:
   - `esi`: `PRIEUyy == 1`, any age (bill component (IV)).
   - `marketplace`: `PRSTXyy == 1` and `MCREVyy != 1`. This group stands in for members "enrolled in such a plan" in component (V), whose plan is an Essential Health Benefits Benchmark Plan (proxy).
   - `medicare_advantage`: `MCRPHOyy == 1` (component (VI)).
4. It converts each year's `TOTSLFyy` to 2024 dollars by the ratio of `moop_per_capita` on 2024-01-01 to its value on January 1 of the data year. The values are 1,425 (2022), 1,528 (2023) and 1,619 (2024), giving factors of 1.136140 (2022), 1.059555 (2023) and 1 (2024).
5. It pools the three years. The weighted median is the smallest value x at which the cumulative `PERWTyyF` share, sorted by value, reaches at least 0.5 (a lower weighted median, with no interpolation). Zeros count unless a column says otherwise.
6. Columns:
   - `median_annual_oop`: weighted median, zeros included, in 2024 dollars.
   - `median_if_positive`: weighted median among person-years with `TOTSLFyy > 0`, in 2024 dollars. This is AHRQ's published statistic, "median expenditure per person with expense".
   - `mean_annual_oop`: weighted mean in 2024 dollars.
   - `share_zero`: weighted share with `TOTSLFyy == 0`.
   - `unweighted_n`: pooled person-years with positive weight.
   - `weighted_persons_millions`: pooled weights divided by 3, giving average annual persons.
   - `median_YYYY_own`: that year's weighted median, zeros included, in its own dollars.

## Results

The table pools 2022-2024 and reports 2024 dollars.

| Category | Median, zeros included | Median, if > 0 | Mean | Share at $0 | Person-years | Persons (M per year) | 2022 median ($2022) | 2023 median ($2023) | 2024 median ($2024) |
|---|---|---|---|---|---|---|---|---|---|
| `esi` | 316.00 | 514.94 | 1,248.62 | 0.1815 | 26,084 | 170.348 | 245 | 313 | 334 |
| `marketplace` | 198.82 | 499.05 | 1,157.35 | 0.2523 | 2,087 | 12.735 | 246 | 172 | 161 |
| `medicare_advantage` | 595.00 | 695.00 | 1,773.27 | 0.0724 | 7,138 | 28.861 | 536 | 532 | 606 |

The script prints these sensitivity checks; they do not go in the CSV. The figures are pooled, in 2024 dollars, and give the median with zeros, then the median if > 0, then person-years.

| Variant | Median | Median if > 0 | n |
|---|---|---|---|
| ESI, aged 0-64 (`AGEyyX`) | 274.42 | 474.91 | 22,791 |
| ESI, no Medicare in year | 273.37 | 473.77 | 22,798 |
| Marketplace, Medicare not excluded | 198.82 | 505.58 | 2,118 |
| Non-group (`PRINGyy == 1`), no Medicare | 291.00 | 615.79 | 498 |
| Medicare Advantage with Part D (`MCRPDyyX == 1`) | 583.00 | 682.35 | 6,478 |
| Medicare, not managed care (`MCRPHOyy == 2`) | 719.44 | 850.82 | 7,467 |
| `INSCOVyy == 1` (any private) | 311.00 | 519.18 | 34,388 |
| All persons | 180.00 | 461.97 | 58,893 |

People aged 65 or older make up 8.7% of the weighted `esi` group, 0.7% of `marketplace` and 90.1% of `medicare_advantage`.

Check: in 2024, the weighted count of persons with `TOTSLF24 == 0` equals 93,657,122 of 339,797,630, matching the HC-256 codebook.

## Caveats

- **National only.** The public files carry census region but no State or county, so these medians do not vary by geography, although the bill asks for State and county data.
- **Person-level, per member.** The bill sums the median over up to 6 qualifying members; the table gives one member's median.
- **Point-in-time coverage, annual spending.** The categories use coverage on 12/31 (or on the date a person left), while `TOTSLFyy` covers the whole year, including months spent under other coverage or uninsured. People out of scope on 12/31 have -1 on the 12/31 items and fall out of all three categories; the same records have `AGEyyX == -1` (inferred: persons who left the population, for example by death or institutionalization).
- **Proxies.** MEPS cannot identify enrollees in an Essential Health Benefits Benchmark Plan, which is a benefit standard rather than a product. Marketplace enrollment (`PRSTXyy`) stands in for it, across all metal tiers and cost-sharing-reduction plans. `medicare_advantage` includes plans without drug coverage; the bill names an MA plan "that provides prescription drug coverage", and restricting to Part D lowers the median to $583. `esi` includes workers and retirees aged 65 or older with employer coverage, some of whom also have Medicare; restricting to people under 65 lowers the median to $274.
- **Zeros matter.** The bill does not say whether zero spenders count. Including them, as the CSV's main column does, lowers the median by 39% for `esi`, 60% for `marketplace` and 14% for `medicare_advantage`, compared with the positive-only figures.
- **Uprating.** CMS per-capita out-of-pocket spending reflects both price and use, so it is not a pure price index. `policyengine_us` 2.2.2 already names it as the `uprating` for its health-expense inputs (for example `prescription_expense`, `inpatient_expense` and `lab_expense`).
- **Year-to-year movement.** The single-year medians shift: `esi` rose from $245 (2022) to $334 (2024) in own dollars, while `marketplace` fell from $246 to $161. AHRQ warns of "uncertainties associated with 2020, 2021, and 2022 data quality" (h256doc section 3.13). The Marketplace decline is within sampling noise: an approximate bootstrap over primary sampling units gives $246 [168, 285] for 2022 and $161 [97, 226] for 2024. Enhanced premium tax credits applied in all three years, so they cannot explain it.
- **Employer coverage held outside the household.** `PRIEUOyy == 1` with `PRIEUyy == 2` (3.1-4.0 million people a year) marks employer coverage through a policyholder outside the household; `esi` leaves it out. Including it moves the `esi` median from $316.00 to $313.63.
- **Medicare enrollees never asked about managed care.** `MCRPHOyy == -15` (5.6-6.2 million people a year, edited into Medicare) is left out of `medicare_advantage`. Allocating them in proportion to known enrollees moves the median from $595.00 to $564.74; counting all of them gives $532.96.
- **Categories overlap.** 12.9 percent of `medicare_advantage` weight also has employer coverage (employer-group MA plans), as the bill's (IV) and (VI) overlap; `marketplace` does not exclude the 16-37 records a year that also report employer coverage.
- **Overlapping panels.** MEPS panels span two years. 8,109 persons appear in both 2022 and 2023, and 8,709 in both 2023 and 2024, so the 58,893 pooled person-years cover 42,075 unique persons, and `unweighted_n` counts person-years.
- **No standard errors.** The h256 documentation says a median's variance needs BRR replicate weights (HC-036BRR), which this build did not download. The marketplace group, about 700 person-years per year, is the thinnest.
- **Data vintage.** HC-256 had an update dated 11/23/2026 that fixed `POVLEV24` (per the project's data-source review). The `h256.dta` member in the downloaded zip is dated 2026-10-29. This table does not use `POVLEV24`, so the figures hold either way.
