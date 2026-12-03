# DOL National Database of Childcare Prices: component (III) child care

H.R. 1428 new 42 U.S.C. 9902(2)(C)(i)(III) adds, "for up to 6 household
members who are under 5 years, the cost of average child care prices for
such children as determined by National Database of Childcare Prices of the
Department of Labor". This source gives those prices per county.

## Source

- File: `NDCP2022.xlsx`, National Database of Childcare Prices, county file
  2008-2022, U.S. Department of Labor, Women's Bureau (prepared by ICF under
  contract GS00F010CA).
- URL: https://www.dol.gov/sites/dolgov/files/WB/NDCP2022.xlsx, linked from
  https://www.dol.gov/agencies/wb/topics/featured-childcare ("Data are
  available from 2008 through 2022").
- Downloaded 2026-12-01T18:41:35Z, 91,691,849 bytes, sha256
  `6722a36474118c1ef3ec0313e610a476c57a880a35f380cb8599841a8d4cce62`
  (from the run's `download.log`; the script checks it).
- Documentation: `National-Database-of-Childcare-Prices-Technical-Report.pdf`
  (September 2024),
  https://www.dol.gov/sites/dolgov/files/WB/National-Database-of-Childcare-Prices-Technical-Report.pdf,
  downloaded 2026-12-01T18:41:37Z, 2,284,334 bytes, sha256
  `7f68a981ad5a5c2e5f2c18c1c58b3c3b0a890dd61011f96dca956b8147e6eb13`.
  Appendix C (from p. 51; price fields pp. 51-62) is the county data
  dictionary; Appendix B (pp. 49-50) lists imputations by state and year. Page numbers below are the
  report's printed numbers.
- Terms: the report calls the NDCP "a public-use data set" (p. 3). DOL's
  copyright page (https://www.dol.gov/general/aboutdol/copyright) treats
  federal materials as generally public domain, asks for credit to the U.S.
  Department of Labor, and bars implying DOL affiliation or endorsement. No
  registration or data use agreement. The data are county aggregates.
- The workbook has one sheet, `County_LevelNDCP_v8_update2008_`: 48,308 rows
  (county by `STUDYYEAR`, 2008-2022) and 370 columns, 3,224 distinct
  `COUNTY_FIPS_CODE` values in 50 states, DC and Puerto Rico. No county-year
  repeats.

## Build

`scripts/hr1428_tables/ndcp_child_care.py` (run with `--xlsx`,
`--out-county`, `--out-state`; optional `--microcosm-h5` prints coverage
counts). It writes:

- `fiscal_lab_comparison/hr1428_line/data/ndcp_child_care_by_county.csv`:
  `county_fips,state,study_year,center_infant_weekly,center_toddler_weekly,center_preschool_weekly,home_infant_weekly,home_toddler_weekly,home_preschool_weekly`
  (2,988 counties).
- `fiscal_lab_comparison/hr1428_line/data/ndcp_child_care_by_state.csv`:
  `state,study_year,` plus the same six price columns (50 rows).

### Fields

| Output column | NDCP column (as spelled in the file) | Appendix C definition |
|---|---|---|
| `county_fips` | `COUNTY_FIPS_CODE` | "Five-digit number"; stored as an integer, so the script zero-pads to 5 characters |
| `state` | `STATE_ABBREVIATION` | Two-letter state abbreviation |
| `study_year` | `STUDYYEAR` | Year the market rate survey data were collected |
| `center_infant_weekly` | `MCINFANT` | Aggregated weekly, full-time median price, center-based care, 0-23 months |
| `center_toddler_weekly` | `MCTODDLER` | Same, 24-35 months |
| `center_preschool_weekly` | `MCPRESCHOOL` | Same, 36 months to school age |
| `home_infant_weekly` | `MFCCINFANT` | Aggregated weekly, full-time median price, family child care, 0-23 months |
| `home_toddler_weekly` | `MFCCTODDLER` | Same, 24-35 months |
| `home_preschool_weekly` | `MFCCPRESCHOOL` | Same, 36 months to school age |

Appendix C spells the price columns `MCInfant`, `MFCCInfant` and so on; the
file uses upper case (`MCINFANT`). The flag columns keep mixed case
(`MCInfant_flag` ... `MFCCPreschool_flag`). The script also reads the
five-digit imputation summaries of the six-month bands behind each group
(`iMCBto5`, `iMC6to11`, `iMC12to17`, `iMC18to23` for center infant;
`iMC24to29`, `iMC30to35` for toddler; `iMC36to41`, `iMC42to47`, `iMC48to53`
for preschool; the same with `iMFCC` for family child care), for the
summary counts only.

### Units

Weekly, full-time, median market-rate price for one child, in nominal
dollars of the row's `study_year`, before any subsidy. The report converts
every reported price mode to weekly (p. 10): hourly x 40, half-day x 10,
daily x 5, monthly x 12/52, yearly / 52. An annual price is weekly x 52
(inferred from that table; the bill names no unit). The county table keeps
each county's study-year dollars; the state table CPI-U-normalizes each
state's county rows to its modal `study_year` before taking the median.

### Method

1. Read the nine columns above plus flags from the sheet; check the sha256.
2. For each county, keep the latest `STUDYYEAR` with a non-missing
   `MCINFANT`, and take all six prices from that same year. A missing value
   in that year (mostly family child care) stays empty; the script does not
   borrow another year's value.
3. State table: for each state, compute the modal `study_year` of its county
   rows (ties would go to the later year; none occur), normalize each county
   row's prices to that modal `study_year` using `policyengine_us`'s annual
   CPI-U series (`gov.hhs.uprating` from 2022, 12-month mean of
   `gov.bls.cpi.cpi_u` for earlier years — the same series `reform.py` uses),
   and take the unweighted median across that state's county rows for each
   price (counties missing a price are skipped for that price). Medians are
   rounded to 0.001.
4. Counties with no `MCINFANT` in any year get no row.

## Results

- 2,988 counties priced; 236 FIPS in the file never have `MCINFANT`:
  Indiana 92 (all), New Mexico 33 (all), Missouri 94 of 115, Alaska 16, Hawaii
  1 (Kauai, 15007). Appendix B marks Indiana and New Mexico "NA" in every
  year; New Mexico moved to a cost-based rate method and the database has
  no price for it (p. 29).
- `study_year`: 2022 for 2,661 counties, 2021 for 160, 2020 for 121, 2019
  for 2, 2018 for 18, 2017 for 12, 2016 for 6, 2015 for 7, 2013 for 1.
  Rows before 2020: AK 5, AR 7 (Arkansas has 2018 for 7 counties; its other
  68 use 2021), CO 2, FL 14, MO 14, NC 1, VA 1, WY 2.
- State modal year: 2022 for 45 states; 2021 for AR, PR and VT; 2020 for
  PA; 2018 for MO.
- Non-missing prices: center infant 2,988, center toddler 2,986, center
  preschool 2,988, home infant 2,845, home toddler 2,842, home preschool
  2,844.
- National medians, unweighted across county rows, weekly dollars of each
  row's study year:

  | Price | Median | 25th pct | 75th pct |
  |---|---|---|---|
  | `center_infant_weekly` | 167.65 | 130.00 | 211.67 |
  | `center_toddler_weekly` | 148.00 | 120.00 | 185.18 |
  | `center_preschool_weekly` | 140.61 | 114.00 | 175.00 |
  | `home_infant_weekly` | 138.00 | 107.50 | 168.18 |
  | `home_toddler_weekly` | 130.61 | 105.54 | 155.77 |
  | `home_preschool_weekly` | 129.28 | 104.55 | 152.48 |

- State medians of center infant prices range from 95.60 (KS) to 490.00
  (DC); CA 353.33, MA 352.00, CT 320.00, PR 80.19.

### Flags and imputation

The `*_flag` columns on the aggregated prices do not mark imputation.
Appendix C (pp. 61-62) defines them as how the group price was formed from
its six-month bands: 1 = every band had the same price, 2 = the mode, 3 =
the highest mode when there were several. On the selected rows:

| Flag | 1 | 2 | 3 | blank |
|---|---|---|---|---|
| `MCInfant_flag` | 1,139 | 958 | 891 | 0 |
| `MCToddler_flag` | 2,625 | 0 | 361 | 2 |
| `MCPreschool_flag` | 2,269 | 22 | 697 | 0 |
| `MFCCInfant_flag` | 1,337 | 802 | 707 | 142 |
| `MFCCToddler_flag` | 2,625 | 0 | 217 | 146 |
| `MFCCPreschool_flag` | 2,228 | 55 | 561 | 144 |

Imputation sits in the five-digit band summaries (`iMC...`, `iMFCC...`,
strings such as `01001`). A "1" in digit 1 means imputed from another age
group (p. 9); digit 2, converted to a weekly price (p. 10); digit 3, county
prices imputed from statewide data by predictive mean matching (p. 14);
digit 4, 50th or 75th percentile imputed from the other (p. 17); digit 5,
imputed for years between study cycles, which also covers one year before
the first and up to two years after the last usable survey (pp. 17-21). Appendix B's code 6, propensity score
match extrapolation from 2018 to 2022 for California, North Carolina and
Virginia (pp. 21-22), has no digit. Counting a group as imputed when any of
its bands has a "1":

| Price | Rows | Any digit | Any digit except 2 | d1 | d2 | d3 | d4 | d5 |
|---|---|---|---|---|---|---|---|---|
| center infant | 2,988 | 2,758 | 2,171 | 5 | 1,432 | 195 | 466 | 2,017 |
| center toddler | 2,986 | 2,756 | 2,168 | 1 | 1,429 | 195 | 466 | 2,014 |
| center preschool | 2,988 | 2,758 | 2,168 | 0 | 1,432 | 195 | 465 | 2,016 |
| home infant | 2,845 | 2,615 | 2,056 | 2 | 1,394 | 192 | 444 | 1,919 |
| home toddler | 2,842 | 2,612 | 2,053 | 1 | 1,390 | 192 | 445 | 1,915 |
| home preschool | 2,844 | 2,614 | 2,054 | 0 | 1,392 | 192 | 445 | 1,917 |

So about 73% of center infant prices carry an imputation other than unit
conversion, mostly digit 5 (estimated from other survey years). Among the
2,661 counties with study year 2022, 1,790 center infant prices carry digit
5. Only 230 counties' center infant prices carry no imputation digit at
all.

## Coverage

### Connecticut

NDCP carries only the eight legacy Connecticut counties (09001, 09003,
09005, 09007, 09009, 09011, 09013, 09015) in every year, 2008-2022, all
priced in 2022. It has no planning-region codes (09110-09190). The report
notes that from 2022 the Census Bureau publishes Connecticut ACS data by
planning region, which left the database's 2022 ACS covariates missing for
those counties (p. 119); the prices are unaffected. Microcosm also uses the
legacy codes, so all eight match one to one. A data source keyed to
planning regions would need a crosswalk; this one does not.

### PolicyEngine county list

2,986 of the 2,988 county codes are in policyengine_us 2.2.2's
`county_fips_2020.csv.gz`. The two that are not are retired codes kept by
the method: 02261 (Valdez-Cordova Census Area, last priced 2018) and 51515
(Bedford City, last priced 2013). They sit in the Alaska and Virginia state
medians; no Microcosm household carries them.

### Microcosm

The Microcosm US 2024 release, household table,
`county_fips` column only, unweighted record counts: 57,240 households in
2,826 counties. The county table matches 2,609 of those counties (2,488 of
them with a home infant price) and 54,704 households (95.57%). Unmatched:
217 counties and 2,536 households, in Indiana (90 counties, 1,141
households), New Mexico (28, 902), Missouri (85, 365), Alaska (13, 91) and
Hawaii (Kauai, 1, 37). Microcosm has no Puerto Rico households; the table's
78 Puerto Rico municipios (study year 2021) go unused.

## Assumptions (inferred, not in the bill)

- "Average child care prices" means NDCP's county median. DOL's January
  2023 issue brief says its average prices "refer to medians" (footnote 5,
  per the run's bill analysis); NDCP publishes no mean.
- The bill picks no care setting. The table keeps center-based and
  family child care prices side by side; a reform must choose one or blend
  them.
- Age mapping by PE age in years: under 2 to infant (0-23 months), 2 to
  toddler (24-35), 3 and 4 to preschool. NDCP's preschool price is the mode
  of its six-month bands from 36 months to school age, including `MC54toSA`
  (an independent check reproduces 99.8 percent of preschool prices only
  with that band), so 4-year-olds are covered. Earlier drafts of this note
  said otherwise; the numbers were never affected.
- Annual cost = weekly x 52, full-time, one child per member under 5, up to
  six.
- No uprating: prices stay in each county's study-year dollars. Moving them
  to a policy year needs an index the bill does not name (DOL's January
  2023 brief uses the CPI-U child care series, CUUR0000SEEB03, per the run's
  bill analysis).

## Caveats

- Prices lag: the newest data year is 2022, and 327 counties' latest priced
  year is earlier (back to 2013).
- Most prices carry imputation (table above): 1,790 of the 2,661 study-year
  2022 center infant prices are estimated from other survey years (digit
  5) rather than surveyed in 2022.
- Keying the latest year on `MCINFANT` drops seven counties that have some
  other price in some year: AK 02050, 02066 and 02188; HI 15007 (Kauai: home
  prices and center preschool, no center infant); MO 29045, 29185 and 29225
  (home infant only).
- Mississippi has family child care prices only through 2018, so all 82
  Mississippi rows (study year 2022) have empty home prices, and its state
  row's home prices are empty too.
- In the selected year, 2 counties lack `MCTODDLER` and 143 lack
  `MFCCINFANT` (146 `MFCCTODDLER`, 144 `MFCCPRESCHOOL`), 82 of them the
  Mississippi rows. Those cells stay empty rather than borrowing another
  year.
- State medians are unweighted across counties, not population-weighted.
  Where a state's counties have different study years (for example,
  Missouri's 21 priced counties span 2016, 2018 and 2020, and 44 of
  Illinois' 102 counties are 2020), the builder CPI-U-normalizes each county
  row to the state's modal `study_year` before taking the median so nominal
  dollars from different years are never mixed.
- 693 county rows (23.2 percent) come from State-years that Appendix B
  (pp. 49-50) lists as excluded: AK 2022, AR 2021, KS 2022, KY 2022, LA
  2022, MI 2022, MO 2020, MT 2022, PA 2020, SC 2022, VT 2021 and WV 2022.
  Every one is a linear-trend extrapolation (pp. 19-21), so Kansas,
  Kentucky, Louisiana, Michigan, Montana, South Carolina and West Virginia
  have no surveyed 2022 price.
- California, North Carolina and Virginia's 2022 rows are propensity-score
  extrapolations from 2018 (Appendix B code 6), and are the only rows whose
  age-group price differs from the mode of its six-month bands.
- The table uses the broad age-group prices, although the report (p. 7)
  "strongly recommend[s]" the six-month bands. The center infant price
  averages 1.6 percent above the plain mean of its four bands.
- Indiana and New Mexico have no prices at any level (2,043 Microcosm
  household records); the reform gives them the national median.
- Prices are market-rate survey medians from state CCDF market rate surveys,
  for full-time care, before subsidies. They are not what families pay on
  average, and they say nothing about use of care. The bill's (III) applies
  them to every member under 5 whether or not the household buys care.
