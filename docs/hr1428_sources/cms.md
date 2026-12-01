# CMS Medicare Advantage / Part D landscape: component (VI) premium

H.R. 1428 new 42 U.S.C. 9902(2)(C)(i)(VI) adds, for up to six Medicare-eligible
household members, "the cost of the premium for the lowest cost Medicare
Advantage plan available that provides prescription drug coverage". This
source gives that premium per county.

## Source

- File: `cy2027-landscape-202611.zip`, CY2027 Medicare Advantage and Part D
  landscape, 202611 refresh.
- URL: https://www.cms.gov/files/zip/cy2027-landscape-202611.zip, linked
  from https://www.cms.gov/medicare/coverage/prescription-drug-coverage
  (Downloads).
- Downloaded 2026-12-01T18:41:06Z, 12,580,399 bytes, sha256
  `0b479aa3babb21d7ed1136c4e354d9451fb45ddb0cc89d60d2dc8d8dd210f62f`
  (from the run's `download.log`; the script checks it).
- Zip members: `CY2027_Landscape_202611/CY2027_Landscape_202611.csv`
  (79,001,281 bytes, used), `CY2027_Landscape_202611/CY2027_Landscape_202611.xlsb`
  (same data, not used), `CY2027_Landscape_202611/CY2027_Landscape_ReadMe_20261101.txt`
  ("Data Last Updated: 11/01/2026"; the 11/01/2026 revision added counties
  to contract service areas).
- Terms: US federal public use file, public domain. CMS's "Link to Us" page
  (https://www.cms.gov/about-cms/web-policies-important-links/about-website/link-to-us)
  says "It is a public domain web site." The download needs no registration
  or data use agreement.
- Coverage, per the README: all approved MA, Cost, SNP and stand-alone PDP
  plans; employer group plans (Plan ID >= 800), Part B only plans and
  National PACE plans are not in the file. Rows are plan-segment by state by
  county.

## Build

`scripts/hr1428_tables/cms_ma_pd.py` (run with `--zip`, `--extract-dir`,
`--out-county`, `--out-state`; optional `--microcosm-h5` prints coverage
counts). It writes:

- `fiscal_lab_comparison/hr1428_line/data/ma_pd_min_premium_by_county.csv`:
  `county_fips,state,county_name,plan_year,min_monthly_premium,n_ma_pd_plans,min_plan_id`
  (3,036 counties). `county_name` is PE's name for the FIPS code.
- `fiscal_lab_comparison/hr1428_line/data/ma_pd_min_premium_by_state.csv`:
  `state,plan_year,median_county_min_monthly_premium,n_counties` (51 rows).
  The median is unweighted across counties that have a qualifying plan.

Premiums are monthly dollars for plan year 2027. Multiply by 12 for an annual
amount.

### Columns used

`Contract Year`, `Contract Category Type`, `State Territory Abbreviation`,
`County Name`, `Contract Plan Segment ID`, `Organization Type`, `Plan Type`,
`Special Needs Plan (SNP) Indicator`, `Part D Coverage Indicator`,
`Sanctioned Plan`, `Monthly Consolidated Premium (Part C + D)`, plus
`Part C Premium` and `Part D Total Premium` as a check, and
`Enrollment Capacity Limit Accepted` for a summary count.

The premium is `Monthly Consolidated Premium (Part C + D)`. README note 15
defines it as `Part C Premium` plus `Part D Total Premium`; the script checks
that sum to the cent on every kept row. Both parts are net of Part A/B rebates
(README notes 7-9, 14). The Part B premium is not part of it.

### Filters

Keep rows with `Contract Category Type` in {MA, MA-PD}, `Part D Coverage
Indicator` = Yes, `Special Needs Plan (SNP) Indicator` = No,
`Organization Type` not "1876 Cost", and `Sanctioned Plan` = No. In the
CY2027 file this set equals `Contract Category Type` = "MA-PD" exactly (the
script fails if that stops holding): 57,213 of 130,315 rows.

- Category counts in the file: MA-PD 57,213; SNP 53,956; MA 17,525 (all with
  Part D "No"); Cost 1,145; PDP 476. The CY2027 file has no MMP category.
  No row is sanctioned.
- Plan types kept: PPO 28,246; HMO-POS 14,143; HMO 11,463; Regional PPO
  2,914; PFFS 447. All 72 MSA rows carry Part D "No" and drop.
- SNPs drop because they restrict enrollment to dual-eligible, chronically
  ill or institutionalized people (`SNP Type`: Dual-Eligible, Chronic or
  Disabling Condition, Institutional). 1876 Cost plans drop because they are
  section 1876 cost contracts, not Medicare Advantage; the README lists
  "Medicare Advantage (MA) Plans, Cost Plans, Special Needs Plans (SNP), and
  stand-alone Prescription Drug Plans (PDP)" as separate groups.

Per county the script takes the minimum premium over plan-segments, counts
distinct `Contract Plan Segment ID` values (`n_ma_pd_plans`), and reports the
first `Contract Plan Segment ID` in sort order among those at the minimum
(`min_plan_id`). Ties are common: 2,644 counties have more than one
plan-segment at the minimum, so `min_plan_id` names one of several.

### County matching

The file has no FIPS or SSA county code, only `State Territory
Abbreviation` and `County Name`. The script maps them to 5-digit FIPS with
PE's own list, `policyengine_us/data/county_fips_2020.csv.gz` in
policyengine_us 2.2.2 (3,235 rows). That is the packaged file
`policyengine_us.tools.geography.county_helpers.load_county_fips_dataset`
falls back to, which `variables/household/demographic/geographic/county/county.py`
uses; the script reads it directly so a stray `./data/` copy cannot shadow it.

- CMS names carry no type suffix ("Autauga"); independent cities end in
  " City" ("Alexandria City", "St. Louis City", "Baltimore City"); accents are
  dropped ("Dona Ana", "Anasco"); "St." matches PE's spelling.
- PE names lose one suffix (County, Parish, Borough, Census Area, City and
  Borough, Municipality, Municipio, Island). Both sides are then
  accent-folded, lowercased, "Saint"/"Sainte" mapped to "st"/"ste", and
  stripped of punctuation and spaces ("DeBaca" = "De Baca", "LaSalle" =
  "La Salle"). "City" stays, so Fairfax (51059) and Fairfax City (51600)
  remain distinct. Suffixes are stripped on the PE side only; stripping CMS
  names too broke IL "Rock Island".
- Result: all 3,036 CMS MA-PD (state, county) pairs match, one-to-one, in 49
  states, DC and Puerto Rico. The script fails on any unmatched name or any
  two names sharing a FIPS code. Spot checks: VA Fairfax 51059 / Fairfax
  City 51600, Franklin 51067 / 51620, Richmond 51159 / 51760, Roanoke 51161 /
  51770; MD Baltimore 24005 / Baltimore City 24510; MO St. Louis 29189 /
  St. Louis City 29510; NV Carson City 32510; NM Dona Ana 35013.
- Connecticut: CMS lists the eight legacy counties (Fairfield ... Windham),
  the same 09001-09015 codes PE's list and Microcosm use, so no
  planning-region crosswalk is needed. All eight have a $0 minimum.
- Alaska has no MA-PD plan in the file (its only row is an "All Counties"
  PDP). American Samoa, Guam, the Northern Mariana Islands and the Virgin
  Islands have PDP rows only.

## Results (plan year 2027)

- Counties with a qualifying plan: 3,036. A $0 minimum: 2,810 (92.6%).
- County minimum, unweighted across counties: mean $4.07, median $0, 90th
  percentile $0, 95th $34, 99th $97, maximum $199 (Latah and Nez Perce, ID,
  one plan each). Counts: $0 2,810; $0.01-$10 21; $10.01-$25 36; $25.01-$50
  78; $50.01-$100 69; above $100 22.
- Plan-segments per county: median 19, mean 18.8, range 1-66; 46 counties
  have one.
- State medians of county minimums are $0 except MN $10, MT $21, SD $34 and
  WY $69. Share of counties at $0 is lowest in WY (0%), MT (13%), SD (25%),
  MN (33%), ID (54%) and WA (62%).
- 185 of PE's 3,143 counties in the 50 states and DC have no qualifying plan:
  AK 30, SD 26, KS 21, ND 21, MN 18, CO 12, MT 9, NE 9, NV 8, VT 8, OK 7,
  OR 6, ID 5, CA 3, UT 2. They have no row in the county table.
- Sensitivity: admitting SNPs with Part D would lower the minimum in 181
  counties and fill 96 no-plan counties. Admitting 1876 Cost plans with
  Part D would lower no minimum and fill 61 no-plan counties.

### Microcosm coverage

Microcosm `populace_us_2024.h5` (release
`microcosm-us-2024-national/populace-us-2024-spm-20260915`), household table,
`county_fips` column only, unweighted record counts: 57,240 households in
2,826 counties. The county table covers 2,674 of those counties and 55,365
households (96.72%). The 1,875 households without a value sit in AK (826),
VT (332), ND (195), SD (194), MN (81), KS (47), NV (41), MT (40), OR (38),
CO (37), ID (14), CA (13), NE (12) and OK (5).

## Caveats

- The landscape lists plans offered, not enrollment, and the minimum ignores
  network, star rating and cost sharing. An enrollee in the $0 plan may face
  higher out-of-pocket costs; component (VI) adds median non-premium
  out-of-pocket costs from MEPS separately.
- The table treats a plan listed for a county as available to everyone in
  it. The file has no partial-county flag; MA service areas can cover part
  of a county (inferred from general knowledge, not checked here). Also, 10
  of the 332 plans named in `min_plan_id` have an accepted enrollment
  capacity limit (`Enrollment Capacity Limit Accepted` = Yes).
- The Part B premium, and any Part B giveback a plan offers, sit outside
  this premium.
- The premiums are for plan year 2027 only. Using them for other years
  needs an assumption; this build reads no other year's file.
- Counties without a qualifying plan (185 PE counties; 3.28% of Microcosm
  households) need a rule the bill does not give. Options (inferred, not
  chosen here): the state median from the state table (none exists for
  Alaska), the national median ($0), or a PDP premium as a stand-in. The
  bill's (C)(iii) also allows "geographic rating area data" for (V) and
  (VI); the landscape file's geography is county (plus `MA Region` for
  regional PPOs), so county is the finest unit it offers.
- Puerto Rico rows are included (78 municipios, all $0); Microcosm has no
  Puerto Rico households.
