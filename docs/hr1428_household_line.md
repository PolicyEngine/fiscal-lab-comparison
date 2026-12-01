# H.R. 1428 with each household's own poverty line

`hr1428_poverty_line` in `fiscal_lab_comparison/reforms.py` prices H.R. 1428 by multiplying today's poverty guideline by 1.97, Fiscal Lab's national average. The bill does something else: it defines a line for each household from the costs it faces in its county. `fiscal_lab_comparison/hr1428_line/` computes that line for every program unit PolicyEngine tests against the guideline, and puts it in place of the guideline from 2030.

## Results from a 2031 sample

[`hr1428_sample_2031.md`](hr1428_sample_2031.md) has the full tables. On a systematic sample of 3,000 Microcosm households, projected to 2031:

- **The line averages 1.98 times today's guideline** (SE 0.01): the mean of each SPM unit's line divided by the guideline for its size, weighted by SPM units. That measure was fixed before any full-sample result was read, and the line code and its defaults have not changed since the first full-sample run (commit 2182a0b), whose ratios match these exactly. The alternates agree within 0.01: weighting by persons gives 1.97, and the ratio of total lines to total guidelines 1.97. Fiscal Lab's central line is about 1.97; nothing here was fitted to it. Tax units average 2.02.
- **It varies by household.** The middle half of SPM units lie between 1.53 and 2.32 times the guideline, and a tenth sit above 2.77. Rent is the largest component on average ($26,400 of a $55,900 mean line), then food, clothing, phone and internet ($17,100) and benchmark premiums for members without employer coverage or Medicare ($9,500). The floor binds for 0.1 percent of units.
- **By State,** the middle 80 percent of the population lives in States averaging 1.64 to 2.39, from Iowa (1.46) to California (2.45); State standard errors run from 0.03 to 0.21. Fiscal Lab's 1.54-2.54 is a different thing, an uncertainty range on its national line (the low and high ends of its basket in each State), so it does not compare with this spread.
- **The overridden variables carry almost all of a parametric 1.97 run.** Setting every overridden line to 1.97 x the guideline gives the same totals as the parametric run for WIC, the ACA credit, Medicare Savings Programs, school meals and CHIP eligibility. The readers left on today's guideline change net income for 18 of 2,999 sample households (0.6 percent, weighted). Fifteen are in Kentucky or West Virginia, whose tax credits stay on today's guideline: $0.71 billion less State tax (SE $0.20 billion). The other three are two Illinois households (TANF, and SNAP with it) and one Nebraska household (child care); one California person's Medicaid eligibility also differs. Each matches its State's reader in the list below, though the variable it moves through is inferred from the State. Too few households move in those programs to publish a dollar figure: the sample suppresses any difference resting on fewer than 10 households.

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

Above 8 members, clause (ii) adds the average incremental cost of a member, (S(8) - S(1)) / 7, to (I) and (II) for each member beyond 8. Clauses (III)-(VI) count members directly.

The line is then floored at today's guideline for the unit's size, as policyengine-us projects it (the CPI-U-uprated HHS guideline): new sec. 673(2)(E)(ii) bars a line "below the poverty line as determined under this paragraph prior to the date of enactment ... adjusted for inflation".

## Assumptions the bill leaves to the Secretary

Each is a named parameter under `gov.contrib.hr1428_line` (keyword arguments of `hr1428_household_line_reform`).

| Choice | Default | Why |
|---|---|---|
| Other basic goods factor (clause (iv)) | 1.2 in every county | The bill sets a county factor "at not less than 1.2" and names no method; 1.2 is its floor and the SPM's flat factor. A higher factor in costly counties raises the line there. |
| Bedrooms by size | 1, 1, 2, 2, 3, 3, 4, 4 for sizes 1-8 | HUD publishes no size-only standard (24 CFR 982.402 leaves it to housing agencies); two persons per bedroom, at least one bedroom. |
| Economies-of-scale multipliers (clause (vi)) | 1.0 for every component and size | The bill requires "appropriate multipliers" but names none. CE percentiles are already taken by household size, and FMRs already scale through bedrooms. |
| Member cap | 6 | Bill text, clauses (III)-(VI). A unit with more qualifying members gets 6 x their average cost. |
| Child care setting | Center-based prices (`child_care_center_share` = 1) | The bill says "average child care prices"; DOL calls its medians averages. A county without a home-based price uses its State's, then the center price. A county with no center infant price in any year uses the State median of county prices; Indiana and New Mexico, with no NDCP prices at all, use the national median of 2022 county prices. |
| Employer coverage and Medicare | A Medicare-eligible member on employer coverage counts in both (IV) and (VI) | Literal reading: (IV) covers members enrolled in employer coverage; (VI) covers members eligible for Medicare; (V) excludes both. |
| Medicare Part B premium | Excluded | (VI) names only the Medicare Advantage plan's premium. The `include_part_b_premium` switch adds it. |
| Counties without an MA plan with drug coverage | The State median of county minimums; $0 where the State has no county with such a plan (Alaska) | The bill gives no rule; 185 of 3,143 counties have no such plan in 2027. The national median of county minimums is $0. |
| Effective year | 2030 | Fiscal Lab: effective December 2029, coverage lines from calendar 2030, SNAP from fiscal 2031. |

Price updating is the reform's own choice throughout: the bill names CPI-U only for (I). FMRs, child care and MA premiums follow CPI-U; out-of-pocket costs follow CMS's projection of out-of-pocket spending per person, which policyengine-us uses for medical expenses.

## Where the line replaces the guideline

From 2030 the reform overrides 14 variables, each at the unit and guideline vintage the original uses:

| Variable | Unit and size | Guideline vintage |
|---|---|---|
| `spm_unit_fpg` | SPM unit | Calendar year |
| `tax_unit_fpg` | Tax unit | Calendar year |
| `snap_fpg` | SNAP unit | October 1 |
| `snap_standard_deduction` | Larger of today's deduction and 8.31 percent of the SNAP unit's monthly line (sizes 1-6), 7 U.S.C. 2014(e)(1)(A) | October 1 |
| `tanf_fpg` | SPM unit | October 1 |
| `tanf_non_cash_fpg` | SNAP unit | Each State's cutover month |
| `msp_fpg` | The person, or the couple if married | Calendar year |
| `wic_income_limit` | SPM unit plus pregnancies, x 185 percent | July 1 |
| `medicaid_income_level` | MAGI household size; tax unit's members | Calendar year |
| `tax_unit_medicaid_income_level` | Tax unit plus pregnancies | Calendar year |
| `medicaid_optional_senior_or_disabled_income_limit` | The person, or the couple | Calendar year |
| `va_medicaid_lifc_income_limit`, `mo_mhf_parent_income_limit` | Convert a State dollar limit into a ratio of the same line `medicaid_income_level` uses, so the dollar limit holds | Calendar year |
| `mo_chip_premium` | Tax unit, two sizes, as in the original | Calendar year and July 1 |

The six Medicaid and CHIP variables call a module-level `fpg()` helper rather than reading `tax_unit_fpg`, so overriding `tax_unit_fpg` alone would miss them. The reform re-runs each original formula with that helper replaced by the household line.

Everything that reads `spm_unit_fpg` (80 files) or `tax_unit_fpg` (12) follows automatically. That includes school meals, the ACA premium tax credit (which reads the prior year's line, so the new line reaches it in 2031), and Lifeline.

## What stays on today's guideline

These read `gov.hhs.fpg` directly at a size, unit or vintage the override cannot supply without State-specific work. They keep today's guideline. The reach check in the sample results measures what they carry, by comparing a structural run in which every overridden line is 1.97 x today's guideline with the parametric 1.97 run, which moves every reader.

- **State programs on the SPM unit's size with a different vintage, cap or floor:** MA LIHEAP (`ma_liheap_fpg`), NE and OH child care (`ne_child_care_subsidy_fpg`, `oh_ccap_fpg`), Ohio Works First (`oh_owf_fpg`), IL weatherization (`il_ihwap_income_eligible`), MA child care fees (`ma_ccfa_fpg`), KS child care (`ks_ccap_family_share`), OR child care (`or_erdc_income_eligible`), LA EZ-SAVE and CA CARE utility discounts (`ca_la_ez_save_fpg`, `ca_care_poverty_line`).
- **State TANF on an assistance unit:** IL (`il_tanf_assistance_unit_fpg`, `il_tanf_initial_employment_deduction_fpg`), KS (`ks_tanf_gross_income_eligible`).
- **One- or two-person lines for State Medicaid pathways:** CA Working Disabled (`ca_wdp_income_eligible`), MS Healthier Mississippi and Working Disabled (`ms_hmw_income_eligible`, `ms_wd_fpg`), IL Family Planning, fixed at 2 persons (`il_fpp_income_level`).
- **State tax credits on a capped tax unit:** KY family size credit, WV low-income family credit.
- **A line at arbitrary sizes:** SC child care copays (`sc_ccap_copay`).
- **Frozen vintages, correctly left alone:** AZ TANF (1992 guideline), MT TANF (2023 guideline), and Indiana TANF's own copy of the guideline.
- **Dollar tables derived from the guideline but stored as dollars:** many State limits; they would not move under either approach.
- **Reforms not used here:** the End Child Poverty Act variants, the repeal of State dependent exemptions, California AB 2591.
- `wic_fpg` also reads the guideline but has no readers; WIC eligibility goes through the overridden `wic_income_limit`.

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
| HUD Fair Market Rents; benchmark premiums | Bundled in policyengine-us | Public domain federal data, as packaged by policyengine-us. |
| PolicyEngine Microcosm US 2024 | Not in this repository | Only weighted aggregates are published. |

The table-building scripts are in `scripts/hr1428_tables/`; each checks the sha256 of its input against the download log and writes aggregates only. Raw files stay outside the repository.

## Caveats

- **One line per unit, with national medians for health costs.** MEPS public files are national, so (IV)-(VI) out-of-pocket costs do not vary by place; the bill asks for State or county data where available.
- **Food in the CE breaks twice in 2023-2024.** From 2023Q2 the Interview survey asks only for all grocery purchases; the table counts 80 percent of them as food, BLS's rule for 2023Q2-2024Q1, and carries the rule forward (an inference). Sizes 6-8 rest on 30-109 records in the percentile band; size 5 to 6 adds $21.
- **CE percentiles by size, not a reference unit.** The bill says "calculated at household sizes from 1 to 8"; the SPM instead takes the band once for a reference unit and scales it. The two readings give different lines for small and large units.
- **FMRs are FY2026, projected by CPI-U.** HUD's FMRs follow rents, which have outpaced CPI-U in recent years. Multi-area counties use policyengine-us's median-area fallback.
- **Child care prices date from 2022 or earlier** (2018 for most of Missouri). Indiana and New Mexico have none and take the national median, so their child care component does not reflect local prices.
- **Medicare eligibility in Microcosm is age 65 or over**: younger people on Medicare through disability are not flagged and get the (V) premium instead.
- **Premiums by rating area.** Vermont and New York price individual coverage without age rating; `slcsp_age_curve_multiplier` follows policyengine-us's treatment.
- **Most MA-PD minimums are $0** (92.6 percent of counties in 2027), so (VI) is mostly the out-of-pocket median unless the Part B premium is included.
- **Units other than the household.** For `msp_fpg` and the senior and disabled Medicaid pathway, a person in a married SPM unit who is not part of the couple gets the 2-person size, as in policyengine-us today, but only their own member costs.
- **Movers, the CSBG 125 percent option, and the Director's simplified variants** (secs. 673(2)(C)(vii), (D)) are not modelled.

## A full 2030-2036 run

Not run yet. What it would take:

- **A runner that takes a structural reform.** The year runner builds simulations through the `policyengine` wrapper, which accepts parameter dictionaries only (`build_reform_dict` in `policyengine/tax_benefit_models/us/model.py`). The household line is a `Reform` class, so a full run needs a runner on `policyengine_us.Microsimulation`, as `scripts/hr1428_sample_run.py` does, carrying over the year runner's year-uprated Microcosm files, its totals, and its injection of the baseline Medicaid denominator into the reform's baseline branch.
- **Machine time.** The full 2031 baseline took 2,736 s at a 23.5 GB peak. One reform run per year is about 45-60 minutes and 25 GB, so 2030-2036 is roughly 6-7 hours run one at a time, each scheduled around the machine's other large jobs; the existing baselines and denominators can be reused if the year files match by sha256.
- **The line alone is cheap.** `spm_unit_fpg` and its inputs on the full file take minutes, not hours, so the national ratio and State spread can be firmed up from all 57,240 households before any program run.
- **Sensitivities multiply it.** Each alternative (a higher other-goods factor, the Part B premium, another bedroom rule, a reference-unit reading of the CE clause) is another seven reform runs.
