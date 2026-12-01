# H.R. 1428 component (I): food, clothing, telephone and internet (BLS CE)

This note documents `fiscal_lab_comparison/hr1428_line/data/ce_fcti_by_size.csv`, built by `scripts/hr1428_tables/ce_fcti.py` from the Bureau of Labor Statistics Consumer Expenditure Survey (CE) Interview public-use microdata (PUMD).

Source: U.S. Bureau of Labor Statistics, Consumer Expenditure Surveys, Public-Use Microdata, Interview files 2020-2025 (https://www.bls.gov/cex/pumd_data.htm). BLS material is in the public domain; BLS asks users to cite it as the source (https://www.bls.gov/opub/copyright-information.htm). The PUMD carry no registration or data use agreement.

## What the bill asks for

H.R. 1428 (Poverty Line Act of 2025), new (C)(i)(I): "a 5-year rolling average of household expenditures for food, clothing, telephone, and internet," "calculated at 83 percent of the averages of the 47th through the 53rd percentiles of spending" "in the Consumer Expenditure Survey of the Bureau of Labor Statistics," adjusted by CPI-U. The lead-in says the line "shall be calculated at household sizes from 1 to 8 members".

Our reading (an interpretation, not settled by the text): rank consumer units (CUs) within each size 1-8 and take the band per size. The bill names no reference unit or equivalence scale. The SPM instead takes one band on an equivalized reference-unit distribution; the bill's (C)(vi) scale multipliers would fit that reading. If the within-size values here feed the line, the (vi) multipliers for (I) should equal 1 to avoid counting scale twice.

## Files used

From `raw/download.log` (downloaded 2026-12-01; the script recomputes the zip hashes and they match):

| File | URL | Bytes | sha256 |
|---|---|---|---|
| intrvw20.zip | https://www.bls.gov/cex/pumd/data/comma/intrvw20.zip | 53,895,332 | de226eaf9b18eb4721e8aca385c94101b8061a74decc5b9f52667c29cf01ba8a |
| intrvw21.zip | https://www.bls.gov/cex/pumd/data/comma/intrvw21.zip | 55,164,199 | 9b449829fd10ee71227a3de044e6b6d67e568cc7c02a759dda14e4b0278697f0 |
| intrvw22.zip | https://www.bls.gov/cex/pumd/data/csv/intrvw22.zip | 47,796,149 | c99a2f47c0084b7a88812b34c56a1a288be2798ff010b2b59dcf87e072773e17 |
| intrvw23.zip | https://www.bls.gov/cex/pumd/data/csv/intrvw23.zip | 46,493,816 | 97e9a17edeee28e77a3fd5a7d874e5f4b9034222be204e25b0d902f4c82235ac |
| intrvw24.zip | https://www.bls.gov/cex/pumd/data/csv/intrvw24.zip | 53,613,162 | 421ec90c2b8469c10f91eac27988f65f5d09fcfa9944e5069bb00b5460677f26 |
| intrvw25.zip | https://www.bls.gov/cex/pumd/data/csv/intrvw25.zip | 41,750,512 | d68d09c237cd14a1c6992f902f972662b40d283e63877e90932a17f5674c2038 |
| ce-pumd-interview-diary-dictionary.xlsx | https://www.bls.gov/cex/pumd/ce-pumd-interview-diary-dictionary.xlsx | 1,353,931 | 5ff987dbe5652b0b44d6f3e5e68a6fb4c4d1339e26d8860b3db27a38e563074d |
| stubs.zip | https://www.bls.gov/cex/pumd/stubs.zip | 1,579,117 | 4e872e7be2ce0923dfa3e7b82f81d28e21d166946a6b390f0b8ee25a42dcc833 |

The dictionary and stubs were read for variable and UCC definitions only.

## Quarters

The zip listings show that each `intrvwYY` package holds `fmliYY2`-`fmliYY4` plus `fmli(YY+1)1`. The 2024 and 2025 packages also re-release their own first quarter as an "x" file (`fmli241x.csv`, `fmli251x.csv`). `QINTRVYR`/`QINTRVMO` confirm that each `fmliYYQ` file holds interviews from calendar quarter Q of year YY.

The primary run uses the 20 files `fmli211` (intrvw20) through `fmli254` (intrvw25), with `fmli241` taken from intrvw23 and `fmli251` from intrvw24, and the matching `mtbi` files. We chose these over the x files for three reasons:

- `fmli241x` has the same 4,688 NEWIDs and identical size, weight, food and apparel values as `fmli241`; telephone differs on 10 (CQ) and 30 (PQ) records.
- `fmli251x` holds only February and March 2025 interviews (2,807 records, recalibrated weights).
- `fmli251` covers January to March (4,602 records).

The x-file run moves results by under 1 percent (sensitivity S3).

`fmli254` holds only December 2025 interviews (1,316 records), because Census did not collect in October and November 2025 (per the BLS PUMD data page, as recorded in this run's data-source notes). Its `FINLWT21` sum is about a third of a full quarter's, so the pooled distribution gives 2025Q4 about a third of a normal quarter's weight. That follows the raw weights, with no rescaling.

## Variables and UCCs

Variable names and formulas come from the "Variables" sheet of the dictionary. UCC titles come from `CE-HG-Inter-YYYY.txt` and `CE-HG-Integ-YYYY.txt` in stubs.zip.

| Component | Source | Definition |
|---|---|---|
| CU size | FMLI `FAM_SIZE` "Number of Members in CU" | 1..7 exact; 8 = 8 or more |
| Weight | FMLI `FINLWT21` "Calibration final weight for the full sample" | used as is |
| Year for CPI | FMLI `QINTRVYR` "Interview year" | 2021-2025 |
| Food, fmli211-fmli241 | FMLI `FOODCQ` + `FOODPQ` "Total food this/last quarter" = `FDHOMECQ` + `FDAWAYCQ` | published by BLS |
| Food, fmli242-fmli254 | FMLI `FDAWAYCQ` + `FDAWAYPQ` + `GROCERCQ` + `GROCERPQ` - 0.20 x MTBI UCC 790210 | `FOODCQ` absent from these files; see below |
| Clothing | FMLI `APPARCQ` + `APPARPQ` "Apparel and services this/last quarter" | fmli212 (2021Q2) on: `ADLTAPCQ` + `CHLDAPCQ` + `GIFTAPCQ` (UCC 720110, 720210, 720310); fmli211 only: `MENBOYCQ` + `WOMGRLCQ` + `CHLDRNCQ` + `FOOTWRCQ` + `OTHAPLCQ` |
| Telephone | FMLI `TELEPHCQ` + `TELEPHPQ` "Telephone services this/last quarter" | SUM(270102, 270104, 270106): 270102 "Cellular phone service", 270104 "Phone cards", 270106 "Residential telephone including VOIP" |
| Internet | MTBI `COST` summed by `NEWID` for UCC 690114 "Computer information services (internet)" and UCC 690116 "Internet services away from home" | all MTBI rows of the interview (its 3-month reference period) |

### Internet and telephone do not overlap

No FMLI summary variable holds internet. `TELEPHCQ`'s formula lists only 270102, 270104 and 270106. In the stubs, 690114 sits under household operations, not under "Telephone services".

The MTBI `EXPNAME` for 690114 is `QADINE1X`-`QADINE3X`, "Total expense for internet access or data services for three/two/one month(s) ago (adjusted for business)". It comes from the same Section 4 Part A "Telephone Expenses" record (`RTYPE` UTA) that feeds 270102 (`TELCEL1X`-`3X`) and 270106 (`TELRES1X`-`3X`). That section also asks `TINTNET`: "Was internet access or data services included in the bill(s)?"

Internet therefore has its own UCC, and adding it to `TELEPHCQ` + `TELEPHPQ` does not double count. We did not confirm from documentation how BLS splits a single bundled amount. Cable and satellite TV (270310) are excluded: the bill does not list them.

690116 comes from `INTAWYX` ("internet or wireless access away from home, at places such as cafes, hotels, or airplane"). It adds a weighted mean of $3.70 a year. Dropping it changes no size by more than $5 (S2).

### Food: definition breaks in the Interview survey

- fmli211-fmli231: food at home is 790240 "Food and non alcoholic beverages" + 190904 "Food prepared by consumer unit on out of town trips". 790240 comes from `JMKGRCQV` "Quarterly expenditure for food and nonalcoholic beverages purchased at grocery store" plus `JOTHSTQV`. Food away is 790410, 190901, 190902, 190903, 790430 and 800700 ("Meals as pay").
- From 2023Q2 (fmli232), the Interview asks only for all grocery store purchases (790210, from `JGREXPQV`, "including nonfood"). Dining out becomes 790400 "Dining out at restaurants, etc. including alcohol" (`JFDBAWQV`). School meals become 190905 "School meals and board".
  - For 2023Q2-2024Q1, the dictionary says BLS "allocated 80 percent of expenses from UCC 790210, 'all grocery purchases, including nonfood,' to UCC 790240", citing https://www.bls.gov/cex/pumd/errata/errata-2023.htm. `FOODCQ` in fmli232-fmli241 includes that allocation; the MTBI ratio 790240/790210 is exactly 0.80 there.
- From fmli242 (2024Q2), FMLI drops `FOODCQ`/`FOODPQ` and sets `FDHOMECQ` to 0 for every record. It adds `GROCERCQ`/`GROCERPQ` = SUM(190904, 790210), with the comment "Updated summary variable taking the place of FDHOME, but including all grocery store purchases". MTBI no longer carries 790240.
  - We extend BLS's own 80 percent rule: food = `FDAWAY` + 190904 + 0.80 x 790210. This extension is our inference; BLS states the rule only for 2023Q2-2024Q1.
- Checks: `FDAWAYCQ`+`PQ`, `FDHOMECQ`+`PQ` (through fmli241), `GROCERCQ`+`PQ` (from fmli242) and `TELEPHCQ`+`PQ` each equal the MTBI sum of their UCCs, within $1, for 100 percent of records in every quarter used.
- Before 2023Q2, the weighted ratio of reported food to all grocery purchases was 0.8648, above BLS's 0.80. Using 0.8648 from 2023Q2 on raises results by about 2 percent (S4).
- Counting all grocery purchases as food from 2024Q2 raises results by 2.6-4.7 percent (S1).

## Method

1. For each CU-quarter record, FCTI = food + clothing + telephone + internet over the 3-month reference period, times 4 for an annual figure. Annualizing by 4 follows common CE practice; we did not confirm it from a BLS SPM document in this work.
2. Convert to 2025 dollars by CPI-U(2025) / CPI-U(`QINTRVYR`). The annual averages come from `policyengine_us` 2.2.2 `gov.bls.cpi.cpi_u`, averaging the months present in each year. That parameter cites the seasonally adjusted series CUSR0000SA0.
   - 2021: 270.970 (12 months); 2022: 292.655 (12); 2023: 304.702 (12); 2024: 313.698 (12); 2025: 321.974 (11 months; October 2025 missing).
3. Pool the 20 quarters (91,881 records; none dropped for missing size or weight).
   - For each size, sort FCTI and give each distinct value the weighted midpoint percentile rank, 100 x (cumulative weight - own weight / 2) / total weight. Tied values share a rank.
   - The band is the records ranked in [47, 53], which hold 5.8-6.1 percent of each size's weight.
   - `band_mean` is the `FINLWT21`-weighted mean FCTI in the band; `annual_fcti_83pct` = 0.83 x `band_mean`.
4. `per_year_avg_83pct`: the same band mean computed separately for each interview year 2021-2025 (2025 dollars), averaged over the five years, times 0.83.
5. `weighted_mean_fcti`: weighted mean FCTI over all records of that size (context only).

Reproduce:

```
.venv/bin/python -I scripts/hr1428_tables/ce_fcti.py \
  --raw-dir <run>/raw/bls-ce --extract-dir <run>/raw/bls-ce/extracted \
  --out fiscal_lab_comparison/hr1428_line/data/ce_fcti_by_size.csv
```

## Results (2025 dollars)

| Size | annual_fcti_83pct | band_mean | per_year_avg_83pct | weighted_mean_fcti | records | band_records |
|---|---|---|---|---|---|---|
| 1 | 6,735.70 | 8,115.30 | 6,751.39 | 9,599.17 | 29,864 | 1,800 |
| 2 | 11,525.86 | 13,886.58 | 11,545.75 | 15,877.54 | 31,306 | 1,841 |
| 3 | 14,136.71 | 17,032.18 | 14,144.37 | 19,051.97 | 12,795 | 784 |
| 4 | 16,717.18 | 20,141.18 | 16,753.88 | 22,479.12 | 10,216 | 617 |
| 5 | 17,823.18 | 21,473.71 | 17,802.41 | 23,828.47 | 4,651 | 289 |
| 6 | 17,844.38 | 21,499.25 | 17,983.68 | 24,226.54 | 1,841 | 109 |
| 7 | 19,733.47 | 23,775.27 | 19,712.07 | 26,277.62 | 762 | 46 |
| 8+ | 20,285.63 | 24,440.52 | 19,968.94 | 26,355.43 | 446 | 30 |

`annual_fcti_83pct` rises with size, but only by $21 from size 5 to size 6.

Food makes up 74-78 percent of band FCTI. Band internet runs from $582 (size 1) to $905 (size 4).

Records by size and interview year:

| Size | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|
| 1 | 6,491 | 6,449 | 6,230 | 5,947 | 4,747 |
| 2 | 6,748 | 6,628 | 6,446 | 6,499 | 4,985 |
| 3 | 2,897 | 2,656 | 2,631 | 2,620 | 1,991 |
| 4 | 2,411 | 2,101 | 2,040 | 2,062 | 1,602 |
| 5 | 1,035 | 1,011 | 1,007 | 910 | 688 |
| 6 | 462 | 410 | 372 | 337 | 260 |
| 7 | 186 | 203 | 154 | 132 | 87 |
| 8+ | 104 | 103 | 110 | 67 | 62 |

Per-year band records for sizes 7 and 8+ number 4-13 a year, so `per_year_avg_83pct` is noisy for those sizes. For size 8+, the 2024 band mean is $21,265 against $23,221-$25,580 in the other years.

Sensitivities (`annual_fcti_83pct`, sizes 1-8; rounded):

| Run | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8+ |
|---|---|---|---|---|---|---|---|---|
| Primary | 6,736 | 11,526 | 14,137 | 16,717 | 17,823 | 17,844 | 19,733 | 20,286 |
| S1 all grocery as food from 2024Q2 | 6,990 | 11,956 | 14,635 | 17,386 | 18,564 | 18,681 | 20,523 | 20,814 |
| S2 internet 690114 only | 6,734 | 11,524 | 14,132 | 16,716 | 17,820 | 17,842 | 19,733 | 20,286 |
| S3 x files for 2024Q1, 2025Q1 | 6,737 | 11,525 | 14,155 | 16,734 | 17,747 | 17,884 | 19,699 | 20,434 |
| S4 food share 0.8648 from 2023Q2 | 6,875 | 11,760 | 14,413 | 17,052 | 18,224 | 18,236 | 20,139 | 20,706 |

## Comparison with BLS published means

We found no published means by CU size in the dictionary or the stubs: the stubs hold the table structure but no values. BLS publishes them in `cu-size-2025.xlsx` (https://www.bls.gov/cex/tables/calendar-year/mean-item-share-average-standard-error/cu-size-2025.xlsx). We did not download that file, so this note makes no comparison.

The published tables also integrate Diary and Interview data, taking food at home from the Diary (inference: Interview food UCCs carry `PUBFLAG` 1, "Not published"). Their means would not match these Interview-only figures even on the same definitions.

## Caveats

- Food changes definition twice inside the window (2023Q2 and 2024Q2). From 2023Q2, dining out includes alcohol; grocery food after 2024Q1 rests on our extension of BLS's 80 percent rule.
- Clothing changes definition at 2021Q2, from fmli212 (the BLS stub marks the new UCCs "Q20212"; the dictionary labels the break 2022Q2, which an independent check found wrong). Adult, child and gift clothing (UCCs 720110, 720210, 720310) replace the older groups: the new definition drops "other apparel products and services" (watches, jewelry, sewing material, shoe repair, laundry and dry cleaning, alteration, rental, storage) and adds gift clothing. Only fmli211 uses the old definition. The independent check sizes each effect at under 1.5 percent: dropping fmli211 raises values 0.5-1.2 percent, adding the dropped group back raises them 0.6-1.2 percent, and dropping gift clothing lowers them 0.4-1.4 percent.
- Counting clothing bought as gifts (UCC 720310) as the consumer unit's own clothing spending is an assumption.
- Food away from home jumps at 2023Q2, when the survey adds a new dining-out question: the weighted mean rises from $914 (fmli231) to $1,203 (fmli232), 30-41 percent year on year, and alcohol was only $46-53 a quarter before. Food at home falls at the same time ($1,890 to $1,752) as the grocery share drops to 0.80. Eleven of the 20 quarters use the new design. No sensitivity for food away was run.
- Each interview is ranked on its own quarter's spending x 4. Ranking each consumer unit on the average of its interviews instead gives values 0.8-3.8 percent higher (independent check); the bill does not say which.
- Size 8 means 8 or more: 176 of its 446 records have 9 or more members. A cell of exactly 8 gives $19,722, $11 below size 7, so the series would not rise at every size.
- Consumer units, not households: about 2.3 percent of records are consumer units that share a household with another (`HHID` non-missing). The bill says household.
- National only. Clause (iii)(I) asks for State-level data where available; FMLI carries `STATE` for 92 percent of records, but this table does not use it.
- The CPI factor uses the interview year, but the reference period is the three months before the interview, so January-March interviews partly report the prior year's spending.
- The CPI series in `policyengine_us` is seasonally adjusted; the 2025 average uses 11 months.
- Weights are pooled raw, so 2025Q4 (December only) and the 2025 year (10 interview months) carry less weight than full periods.
- The bill's "averages of the 47th through the 53rd percentiles" is read as the weighted mean of records ranked 47-53 (SPM-style). Averaging the seven percentile values 47, 48, ..., 53 is another reading; we did not compute it.
- Unlike the SPM, the figures add no in-kind food benefits, use no equivalence scale and no children-only sample, and deflate with CPI-U (as the bill says), not the SPM's FCSU index.
- The bill says 83 percent. BLS moved the SPM share to 82 percent in its July 2026 correction (per this run's data-source notes).
- 141 size-1 records and 14 others have FCTI of $0 or less. They sit far below the band.
- Size 6-8 cells are thin (30-109 band records pooled). The size 5 to 6 step is probably within sampling noise (inferred; no standard errors computed).
- No standard errors are computed. FMLI carries 44 replicate weights (`WTREP01`-`WTREP44`), which this note does not use.
