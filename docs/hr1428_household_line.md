# H.R. 1428 with each household's own poverty line

`hr1428_poverty_line` in `fiscal_lab_comparison/reforms.py` prices H.R. 1428 by multiplying today's poverty guideline by 1.97, Fiscal Lab's national average. The bill does something else: it defines a line for each household from the costs it faces in its county. `fiscal_lab_comparison/hr1428_line/` computes that line for the main program units PolicyEngine tests against the guideline, and puts it in place of the guideline there from 2030; the readers it leaves on today's guideline are listed below. That programs which use the HHS guideline today would use the new line is an assumption this reform shares with the parametric run: the bill rewrites only the CSBG definition and asks OMB to report which laws to update (sec. 4).

## Results from a 2031 sample

[`hr1428_sample_2031.md`](hr1428_sample_2031.md) has the full tables. On a systematic sample of 3,000 Microcosm households, projected to 2031:

- **The line averages 1.98 times today's guideline** (SE 0.01): the mean of each SPM unit's line divided by the guideline for its size, weighted by SPM units. It is the measure the script logged from its first full-sample run (commit 2182a0b), whose displayed ratios agree with these, and weighting by persons gives 1.971. Because Alaska is a separate statutory guideline region with only 6 sample households (below the 10-household threshold), dollar-weighted national totals (`ratio_of_totals`, mean line and guideline dollars) and the six unfloored component means are withheld in the published 2031 sample so neither Alaska's mean nor the 5-household floor adjustment can be reconstructed from the combined release. Fiscal Lab's central line is about 1.97; nothing here was fitted to it. Tax units average 2.02. The line uses the lowest other basic goods factor the bill allows, 1.2, on (I) and (II); raising that factor to 1.3 would push the line well above Fiscal Lab's 1.97. Fiscal Lab does not publish the factor it used, so the closeness of 1.98 to 1.97 depends on that choice.
- **It varies by household.** The middle half of SPM units lie between 1.53 and 2.32 times the guideline, and a tenth sit above 2.77. The floor binds for 5 sample households; because 5 is below the 10-household publication threshold, both the floor share and the six unfloored component dollar means are withheld in the published 2031 sample.
- **By State,** weighting each of the 45 shown States by population, the 10th and 90th percentiles of State means are 1.64 and 2.39 (interpolated). California, with an eighth of the population, is highest at 2.45 (SE 0.04), then New York at 2.32. The lowest, Iowa (1.46), Idaho (1.51) and Kansas (1.52), are within sampling error of one another; State standard errors run from 0.03 to 0.21. Rent, child care and premiums are the geographically varying price inputs, but State mean ratios do not isolate geographic price effects alone: national CE prices still vary by unit size, so State differences in unit-size distributions, health-coverage mix, and the Alaska and Hawaii guideline denominators also matter. Fiscal Lab's 1.54-2.54 is a different thing, an uncertainty range on its national line (the low and high ends of its basket in each State), so it does not compare with this spread.
- **Reach check (flat structural A vs parametric B at 1.97 x today's guideline).** In the 2,999-household sample, 0 sampled households differ between A and B on WIC, ACA premium tax credits, Medicare Savings Programs, school meals, or household CHIP eligible-person counts (an observed count only; a systematic PPS draw with one random start does not support a population bound from zero sample hits, and household counts do not detect an intra-household swap of which person qualifies). Nonzero sample differences appear in State income tax (15 sample households: 12 in KY, 3 in WV; B - A = -$0.71 billion, SE $0.20 billion, out of the parametric run's $1.34 billion cut), federal SNAP (2 in IL), TANF (2 in IL), State benefits (1 in NE), child care subsidies (1 in NE), and household Medicaid eligible-person counts (1 in CA). Across all programs, 18 sample households (0.6 percent, weighted) have a different net income under B than under A; the run log records State counts by program rather than household overlap across programs, so matching those State counts to specific unpatched variables on the list below (KY and WV tax credits, IL TANF assistance-unit lines and SNAP interaction, NE child care and State benefits, CA Working Disabled) is a hypothesis rather than a verified decomposition. Totals are withheld whenever a published total or a checked linear contrast across published totals (including pairwise differences and multi-run contrasts) rests on fewer than 10 sample households.

## Run it

```bash
uv sync --all-groups
uv run pytest tests/test_hr1428_line.py                    # hand-built households, about 3 minutes
uv run python scripts/hr1428_sample_run.py --release PATH/TO/MICROCOSM_US_2024.h5 --reach
```

```python
from fiscal_lab_comparison.hr1428_line import hr1428_household_line_reform
from policyengine_us import Microsimulation

sim = Microsimulation(dataset=..., reform=hr1428_household_line_reform())
# Named sensitivities, e.g.:
hr1428_household_line_reform(other_basic_goods_factor=1.3, include_part_b_premium=True)
```

## The line

New CSBG sec. 673(2)(C)(i) sums six components for a household of a given size in a given county. The reform computes each in the simulation year's dollars.

| Clause | Component | Source | Brought to the simulation year by |
|---|---|---|---|
| (I) | Food, clothing, telephone and internet: 83 percent of the mean of the 47th-53rd percentile band of spending, by household size 1-8, pooled over 2021-2025, x the other basic goods factor | BLS Consumer Expenditure Survey Interview files ([note](hr1428_sources/ce.md)) | CPI-U from 2025 dollars |
| (II) | Fair Market Rent for the bedroom count for the household's size, x 12, x the other basic goods factor | HUD FMRs bundled in policyengine-us (FY2025, FY2026) | CPI-U from the FMR's fiscal year |
| (III) | Child care for each member under 5 (up to 6): the county's weekly full-time median price for the child's age group (infant under 2, toddler 2, preschool 3-4), x 52 | DOL National Database of Childcare Prices ([note](hr1428_sources/ndcp.md)) | CPI-U from the county's study year |
| (IV) | For each member on employer coverage (up to 6): median non-premium out-of-pocket cost | AHRQ MEPS-HC 2022-2024 ([note](hr1428_sources/meps.md)) | CMS out-of-pocket spending per person from 2024 |
| (V) | For each member neither on employer coverage nor Medicare-eligible (up to 6): the age-rated benchmark (second-lowest silver) premium for the household's rating area, plus the MEPS median for Marketplace enrollees | `slcsp_age_0` x `slcsp_age_curve_multiplier` in policyengine-us; MEPS-HC | policyengine-us's ACA premium uprating; CMS out-of-pocket index |
| (VI) | For each Medicare-eligible member (up to 6): the county's lowest Medicare Advantage plan premium with drug coverage, x 12, plus the MEPS median for Medicare Advantage enrollees | CMS 2027 Medicare Advantage landscape ([note](hr1428_sources/cms.md)) | CPI-U from 2027; CMS out-of-pocket index |

Above 8 members, clause (ii) directs the Secretary to add "the average incremental cost" of an additional household member. Applying `(S(8) - S(1)) / 7` per extra member to (I) and (II) is this model's choice. Clauses (III)-(VI) count qualifying members directly up to each clause's cap of 6: a ninth member still adds child-care or health costs whenever that clause's cap has room, and once a clause's cap binds, adding a lower-cost member lowers `6 x average cost` for that clause.

The line is then floored at today's guideline for the unit's size, as policyengine-us projects it (the CPI-U-uprated HHS guideline): new sec. 673(2)(E)(ii) bars a line "below the poverty line as determined under this paragraph prior to the date of enactment ... adjusted for inflation".

## Assumptions the bill leaves to the Secretary, and readings of its text

The first group are named parameters under `gov.contrib.hr1428_line` (keyword arguments of `hr1428_household_line_reform`). The second group are fixed in the code.

| Choice | Default | Why |
|---|---|---|
| Other basic goods factor (clause (iv)) | 1.2 in every county | The bill sets a factor at the county level "at not less than at 1.2" and names no method; 1.2 is its floor and the SPM's flat factor. The parameter is one value for every county, so it cannot vary by county as the bill allows. |
| Bedrooms by size | 1, 1, 2, 2, 3, 3, 4, 4 for sizes 1-8 | HUD publishes no size-only standard (24 CFR 982.402 leaves it to housing agencies); two persons per bedroom, at least one bedroom. |
| Economies-of-scale multipliers (clause (vi)) | 1.0 for every component and size | The bill requires "appropriate multipliers" but names none. CE percentiles are already taken by household size, and FMRs already scale through bedrooms. |
| Member cap | 6 | Bill text, clauses (III)-(VI) ("for up to 6 household members"). When more than 6 members qualify in a clause, this model uses `6 x average cost` of the qualifying members (which is not monotone in headcount: adding a 7th lower-cost member reduces that average). |
| Child care setting | Center-based prices (`child_care_center_share` = 1) | The bill says "average child care prices"; DOL calls its medians averages. Each source (county, State, national) is uprated from its own study year by CPI-U before falling back. A county without a home-based price uses its State's uprated price, then the center price; Indiana and New Mexico, with no NDCP prices at all, use the uprated national median of 2022 county prices. |
| Employer coverage and Medicare | A Medicare-eligible member on employer coverage counts in both (IV) and (VI) | (IV) covers members enrolled in employer coverage and (VI) members eligible for Medicare; neither clause excludes the other. |
| Medicare Part B premium | Excluded | (VI) names only the Medicare Advantage plan's premium. The `include_part_b_premium` switch adds it. |
| Counties without an MA plan with drug coverage | The State median of county minimums; $0 where the State has no county with such a plan (Alaska) | The bill gives no rule; 185 of 3,143 counties have no such plan in 2027. The national median of county minimums is $0. |
| Effective year | 2030 | Fiscal Lab: effective December 2029, coverage lines from calendar 2030, SNAP from fiscal 2031. |
| **Fixed in the code** | | |
| Who falls in (V) | Members neither on employer coverage nor eligible for Medicare | The bill says "members who are not otherwise enrolled in an employer-sponsored health care plan or are eligible for Medicare". Read as a list of exclusions, (V) is everyone (IV) and (VI) leave out; that is the reading here, because it gives each member one premium. Read word for word, the repeated "are" can also mean (V) adds a benchmark premium for every Medicare-eligible member, on top of (VI). That reading would raise a single 70-year-old's line in Los Angeles from 2.66 to about 3.68 times the guideline, and in Polk County, Iowa, from 1.56 to about 2.46. |
| (V) premium | The age-rated second-lowest silver (SLCSP) premium for the household's rating area | The bill names "the premium of an Essential Health Benefits Benchmark Plan defined by the Secretary". The EHB benchmark plan (45 CFR 156.20) is a benefit standard with no premium of its own, so the Secretary would have to price it; the SLCSP, the ACA's benchmark for premium credits, is a stand-in. |
| (I) geography | National, by household size | The bill says the Secretary "shall ... use State-level data". The CE carries a State code for most records, but nationally sizes 6-8 already rest on 30-109 records in the band, so State-by-size cells would be far thinner. (I) does not vary by place directly, though State differences in household-size composition still affect State mean ratios. |
| (I) by household size | CE percentiles taken separately at each size 1-8 | The bill says the line is calculated at sizes 1 to 8 and that multipliers adjust for economies of scale. Taking the band once for a reference unit and scaling it, as the SPM does, also fits the text; with the SPM's three-parameter scale and a two-adult, two-child reference unit, it would raise (I) for one person by about 15 percent and for eight by about 18 percent, and lower it for two by about 5 percent. |
| (I) averaging | One band from 2021-2025 pooled, held in real terms and moved by CPI-U | The bill asks for a 5-year rolling average. The pooled band and the mean of five annual bands differ by at most 1.6 percent at any size; the window does not roll forward after 2025. |
| Above 8 members (clause (ii)) | `(S(8) - S(1)) / 7` per extra member, on (I) and (II) | The bill requires "the average incremental cost" and names no formula; applying `(S(8) - S(1)) / 7` to (I) and (II) is the model's convention. Clauses (III)-(VI) count qualifying members directly up to 6 per clause, so a ninth member can still add child-care or health costs when a clause has fewer than 6 qualifying members, while adding a lower-cost member above 6 reduces `6 x average cost`. CE size 8 already means 8 or more. |
| Floor (E)(ii) | Today's guideline for each program unit's size | The bill bars a line below today's "for any State or county"; flooring each unit's line is the reform's reading. |

Price updating is the reform's own choice throughout: the bill names CPI-U only for (I). FMRs, child care and MA premiums follow CPI-U; out-of-pocket costs follow CMS's projection of out-of-pocket spending per person, which policyengine-us uses for medical expenses.

## Where the line replaces the guideline

From 2030 the reform overrides 18 variables, each at the unit and guideline vintage the original uses:

| Variable | Unit and size | Guideline vintage |
|---|---|---|
| `spm_unit_fpg` | SPM unit | Calendar year |
| `tax_unit_fpg` | Tax unit | Calendar year |
| `aca_magi_fraction` | Tax unit (current-year county, size, ages and coverage on prior-year prices), 26 U.S.C. 36B | Prior calendar year (in effect from 2031) |
| `pell_grant_eligibility_type` | Tax unit (current-year household on prior-prior-year prices) | Prior-prior calendar year (in effect from 2032) |
| `al_ccsp_income_eligible`, `al_ccsp_weekly_copay_per_child` | Alabama CCSP SPM unit (current-year household on prior-year prices) | Prior calendar year (in effect from 2031) |
| `snap_fpg` | SNAP unit | October 1 |
| `snap_standard_deduction` | Larger of today's deduction and 8.31 percent of a 1-6 person SNAP reference line (sizes above 6 scale member costs by `6 / snap_unit_size`), 7 U.S.C. 2014(e)(1)(A) | October 1 |
| `tanf_fpg` | SPM unit | October 1 |
| `tanf_non_cash_fpg` | SNAP unit | Each State's cutover month |
| `msp_fpg` | The person, or the couple if married | Calendar year |
| `wic_income_limit` | SPM unit plus pregnancies, x 185 percent | July 1 |
| `medicaid_income_level` | Applicant's MAGI Medicaid household (cohabitating separate spouses, non-filer family rules, and claiming tax units, matching `medicaid_household_size`) | Calendar year |
| `tax_unit_medicaid_income_level` | Tax unit plus pregnancies | Calendar year |
| `medicaid_optional_senior_or_disabled_income_limit` | The person, or the couple | Calendar year |
| `va_medicaid_lifc_income_limit`, `mo_mhf_parent_income_limit` | Convert a State dollar limit into a ratio of the same line `medicaid_income_level` uses, so the dollar limit holds | Calendar year |
| `mo_chip_premium` | Tax unit, two sizes, as in the original | Calendar year and July 1 |

The six Medicaid and CHIP variables call a module-level `fpg()` helper rather than reading `tax_unit_fpg`, so overriding `tax_unit_fpg` alone would miss them. The reform re-runs each original formula with that helper replaced by the household line.

Everything that reads `spm_unit_fpg` (80 files) or `tax_unit_fpg` (12) follows automatically. That includes school meals, Lifeline, and (through its own override separating household snapshot from prior-year price vintage) the ACA premium tax credit, which takes effect in 2031.

## What stays on today's guideline

These read `gov.hhs.fpg` directly, or call the `fpg()` helper the Medicaid overrides swap, at a size, unit or vintage none of the 18 overrides supplies. They keep today's guideline. Some could follow with a small override of their own: Nebraska and Ohio child care read the SPM-unit line with the October 1 vintage that `tanf_fpg` already computes, and Ohio Works First reads it with WIC's July 1 vintage. The reach check in the sample results measures what they carry, by comparing a structural run in which every overridden line is 1.97 x today's guideline with the parametric 1.97 run, which moves every reader.

- **State programs on the SPM unit's size with a different vintage, cap or floor:** MA LIHEAP (`ma_liheap_fpg`), NE and OH child care (`ne_child_care_subsidy_fpg`, `oh_ccap_fpg`), Ohio Works First (`oh_owf_fpg`), IL weatherization (`il_ihwap_income_eligible`), MA child care fees (`ma_ccfa_fpg`), KS child care (`ks_ccap_family_share`), OR child care (`or_erdc_income_eligible`), LA EZ-SAVE and CA CARE utility discounts (`ca_la_ez_save_fpg`, `ca_care_poverty_line`).
- **State TANF on an assistance unit:** IL (`il_tanf_assistance_unit_fpg`, `il_tanf_initial_employment_deduction_fpg`), KS (`ks_tanf_gross_income_eligible`).
- **One- or two-person lines for State Medicaid pathways:** CA Working Disabled (`ca_wdp_income_eligible`), MS Healthier Mississippi and Working Disabled (`ms_hmw_income_eligible`, `ms_wd_fpg`), IL Family Planning, fixed at 2 persons (`il_fpp_income_level`).
- **State tax credits on a capped tax unit:** KY family size credit, WV low-income family credit.
- **A line at arbitrary sizes:** SC child care copays (`sc_ccap_copay`).
- **Frozen vintages, correctly left alone:** AZ TANF (1992 guideline), MT TANF (2023 guideline), and Indiana TANF's own copy of the guideline.
- **Dollar tables derived from the guideline but stored as dollars:** many State limits; they would not move under either approach.
- **Reforms not used here:** the End Child Poverty Act variants, the repeal of State dependent exemptions, California AB 2591.
- `wic_fpg` inherits the reformed `spm_unit_fpg` and adds the baseline `gov.hhs.fpg.additional_person` increment for pregnancies, but has no downstream readers; live WIC eligibility goes through the overridden `wic_income_limit`.

## Tests

`tests/test_hr1428_line.py` checks, on hand-built households with small hand-made tables (so a data rebuild does not move them):

- each component against a hand calculation, and `spm_unit_fpg` and `tax_unit_fpg` against their sum;
- the age-rated benchmark premium, child care age groups, the home-price fallback to the State, the State fallback for a county with no price, the national fallback for a State with none, and the member cap;
- the coverage categories, the Part B switch, the floor, the size-above-8 increment, the bedroom and factor assumptions, and the economies-of-scale multipliers;
- timing: every overridden variable equals the baseline in 2029 in California, Virginia and Missouri; SNAP, TANF and the SNAP deduction switch in October 2030 and WIC in July 2030; SNAP in 2031 reads the 2030 line;
- that the Virginia LIFC dollar limit survives the change of line, and that the flat mode gives 1.97 x today's guideline;
- invariants over many inputs (Hypothesis): the line never falls below the guideline, (I) + (II) never fall as size rises, and more member costs never lower the line;
- the committed tables' shape and signs.

## Data sources and licences

| Source | File | Terms |
|---|---|---|
| BLS Consumer Expenditure Survey public-use microdata, Interview 2020-2025 | `ce_fcti_by_size.csv` | Public domain; BLS asks to be cited. No registration. |
| DOL Women's Bureau, National Database of Childcare Prices 2008-2022 | `ndcp_child_care_by_county.csv`, `ndcp_child_care_by_state.csv` | Federal public-use data set, public domain; credit DOL, imply no endorsement. |
| AHRQ Medical Expenditure Panel Survey, Household Component full-year files 2022-2024 (HC-243, HC-251, HC-256) | `meps_median_oop.csv` | Free, no registration; statutory terms (PHS Act secs. 308(d), 903(c)): statistical use only, no re-identification, no linkage to identifiable records; cite AHRQ and MEPS. Only national medians are in this repository. |
| CMS Medicare Advantage and Part D landscape, contract year 2027 | `ma_pd_min_premium_by_county.csv`, `ma_pd_min_premium_by_state.csv` | Public use file, public domain. |
| HUD Fair Market Rents | Bundled in policyengine-us | Public domain federal data, as packaged by policyengine-us. |
| Benchmark (second-lowest silver) premiums by rating area and their uprating | Bundled in policyengine-us | Derived by policyengine-us from KFF's published ZIP and county premiums and KFF's average benchmark premiums, not federal data; cite KFF. Nothing from KFF is redistributed here. |
| CPI-U (BLS), CMS out-of-pocket spending per person (National Health Expenditure projections), the Medicare Part B premium, ACA age curves, today's HHS guidelines | Bundled in policyengine-us | Public domain federal data, as packaged by policyengine-us. |
| PolicyEngine Microcosm US 2024 | Not in this repository | A calibrated synthetic dataset PolicyEngine publishes openly under the MIT licence. This repository holds none of it and publishes only weighted aggregates of simulations on a sample of it, with no total resting on fewer than 10 sample households. |

The table-building scripts are in `scripts/hr1428_tables/`; each checks the sha256 of its input against the download log and writes aggregates only. Raw files stay outside the repository.

## Caveats

- **National data for (I) and for health costs.** CE food, clothing, telephone and internet are national, and MEPS public files are national, so (I) and the (IV)-(VI) out-of-pocket costs do not vary by place; the bill asks for State-level data and county data where available.
- **Food in the CE breaks twice in 2023-2024.** From 2023Q2 the Interview survey asks only for all grocery purchases; the table counts 80 percent of them as food, BLS's rule for 2023Q2-2024Q1, and carries the rule forward (an inference). Sizes 6-8 rest on 30-109 records in the percentile band; size 5 to 6 adds $21.
- **CE percentiles by size, not a reference unit.** Both readings fit the bill, which calculates the line at sizes 1 to 8 and asks for economies-of-scale multipliers; the SPM takes the band once for a reference unit and scales it. The two give different lines for small and large units (see the assumptions table).
- **FMRs are FY2026 (FY2025 for legacy Connecticut counties), projected by CPI-U.** HUD's FMRs follow rents, which have outpaced CPI-U in recent years. Multi-area counties use policyengine-us's median-area fallback.
- **Child care prices date from 2022 or earlier** (2018 for most of Missouri). Indiana and New Mexico have none and take the national median, so their child care component does not reflect local prices.
- **Medicare eligibility in Microcosm is age 65 or over**: younger people on Medicare through disability are not flagged and get the (V) premium instead.
- **Premiums by rating area.** Vermont and New York price individual coverage without age rating; `slcsp_age_curve_multiplier` follows policyengine-us's treatment.
- **Most MA-PD minimums are $0** (92.6 percent of counties in 2027), so (VI) is mostly the out-of-pocket median unless the Part B premium is included.
- **Units other than the household.** For `msp_fpg`, a person in a married SPM unit who is not part of the couple gets the 2-person size (as in policyengine-us today) with only their own marital unit's member costs. `medicaid_optional_senior_or_disabled_income_limit` uses the person's actual marital-unit size (`marital_unit.nb_persons() == 2`), matching the marital unit whose member costs it sums.
- **Counties without a Fair Market Rent get no housing component** (unlike child care and MA premiums, which fall back to the State): the line then rests on the other components or the floor. Every county in the Microcosm file has an FY2025 FMR.
- **Movers' safe harbor (sec. 673(2)(E)(i)), the CSBG 125 percent option, and the Director's simplified variants** (secs. 673(2)(C)(vii), (D)) are not modelled.

## A full 2030-2036 run

Not run yet. What it would take:

- **A runner that takes a structural reform.** The year runner builds simulations through the `policyengine` wrapper, which accepts parameter dictionaries only (`build_reform_dict` in `policyengine/tax_benefit_models/us/model.py`). The household line is a `Reform` class, so a full run needs a runner on `policyengine_us.Microsimulation`, as `scripts/hr1428_sample_run.py` does, carrying over the year runner's year-uprated Microcosm files, its totals, and its injection of the baseline Medicaid denominator into the reform's baseline branch.
- **Machine time.** The full 2031 baseline took 2,736 s at a 23.5 GB peak. One reform run per year is about 45-60 minutes and 25 GB, so 2030-2036 is roughly 6-7 hours run one at a time, each scheduled around the machine's other large jobs; the existing baselines and denominators can be reused if the year files match by sha256.
- **The line alone is cheap.** `spm_unit_fpg` and its inputs on the full file take minutes, not hours, so the national ratio and State spread can be firmed up from all 57,240 households before any program run.
- **Prior-year inputs.** Every lagged guideline reader in the reform (ACA `aca_magi_fraction`, Alabama CCSP `al_ccsp_income_eligible` / `al_ccsp_weekly_copay_per_child`, Pell Grant `pell_grant_eligibility_type`, SNAP, TANF, `tanf_non_cash_fpg`, WIC, and Missouri CHIP's chart tier) separates the household snapshot from the price vintage: each evaluates the current year's county, ages, coverage and unit membership on the lagged guideline year's prices, so a runner on separate single-year files does not need prior-year household inputs and never mixes costs across a move or coverage change.
- **Sensitivities multiply it.** Each alternative (a higher other-goods factor, the Part B premium, the word-for-word reading of (V), another bedroom rule, a reference-unit reading of the CE clause) is another seven reform runs.
