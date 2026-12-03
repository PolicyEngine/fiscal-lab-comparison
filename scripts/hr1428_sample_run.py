"""H.R. 1428's household line on a Microcosm sample: aggregates only.

Draws a systematic probability-proportional-to-size sample of at most
``--households`` households from the Microcosm US 2024 release (sorted by
State, county and household id, so every State is represented in proportion
to its weight), gives each sampled household the weight ``hits x W / n``, and
computes for ``--year``:

1. The line/guideline ratio for every SPM unit and tax unit. The headline,
   fixed before any full-sample result was read, is the SPM-unit-weighted mean of each
   unit's ratio; the person-weighted mean and the ratio of weighted totals are
   alternates. Also: percentiles, the share of units at the floor, the mean of
   each component, the ratio by unit size, each State's person-weighted mean
   with a bootstrap standard error (States with fewer than ``--min-cell``
   sample households are pooled, not shown), and how often each lookup falls
   back to a coarser geography or to zero.
2. With ``--reach``: program totals under the structural reform in its
   diagnostic flat mode (every overridden line = 1.97 x today's guideline)
   against the repository's parametric ``hr1428_poverty_line`` (the guideline
   parameter x 1.97). The two differ only through guideline readers the
   structural reform leaves alone. Medicaid and CHIP appear as eligible-person
   counts, never dollars. The baseline and the household line are reported
   beside them. Every sampled household carries about the same weight, so the
   gap between any two published totals must not rest on fewer than
   ``--min-cell`` sample households: totals are published run by run, and a
   run's total for a program is withheld when it differs from an
   already-published run's total on between 1 and ``--min-cell`` - 1 sample
   households. B - A is shown only when both totals are. Counts of differing
   households are always written.

Every number written is a weighted aggregate or a count, and no published
figure, nor the gap between two published totals, rests on fewer than
``--min-cell`` sample households, except a count of households.
Nothing record-level is written to disk; the run log gets, for each program,
how many differing households fall in each State, so an attribution can be
checked by hand. Run from the repository root:

    .venv/bin/python scripts/hr1428_sample_run.py --release PATH/TO/MICROCOSM_US_2024.h5 --reach
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import resource
import subprocess
import sys
import time
from functools import lru_cache
from importlib import metadata
from itertools import combinations, product
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fiscal_lab_comparison.hr1428_line import get_tables, hr1428_household_line_reform  # noqa: E402
from fiscal_lab_comparison.hr1428_line import reform as hr  # noqa: E402

ENTITIES = ("person", "household", "tax_unit", "spm_unit", "family", "marital_unit")
LINKS = {
    "tax_unit": "person_tax_unit_id",
    "spm_unit": "person_spm_unit_id",
    "family": "person_family_id",
    "marital_unit": "person_marital_unit_id",
}
# Program totals for the reach check: dollars, except Medicaid and CHIP,
# which appear only as eligible-person counts.
DOLLARS = {
    "snap": "SNAP",
    "wic": "WIC",
    "tanf": "TANF",
    "aca_ptc": "ACA premium tax credit",
    "msp": "Medicare Savings Programs",
    "school_meal_net_subsidy": "School meals",
    "child_care_subsidies": "Child care subsidies",
    "household_state_benefits": "State benefits",
    # KY's family size credit and WV's low-income family credit read the
    # guideline directly.
    "state_income_tax": "State income tax",
}
COUNTS = {
    "is_medicaid_eligible": "Medicaid-eligible persons",
    "is_chip_eligible": "CHIP-eligible persons",
}
# Compared between runs as a count of households that differ, never summed:
# it may carry Medicaid.
NET_INCOME = "household_net_income"
FLAT_FACTOR = 1.97
FIRST_YEAR = hr.FIRST_YEAR
LAST_YEAR = 2036


def log(message: str) -> None:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9  # macOS: bytes
    print(f"[{time.strftime('%H:%M:%S')}] peak {rss:.1f} GB  {message}", flush=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Sample
# ---------------------------------------------------------------------------


def pps_sample(household: pd.DataFrame, n: int, seed: int) -> tuple[pd.DataFrame, dict]:
    """Systematic PPS: n points at a random start and fixed step W/n along the
    households' cumulative weights, sorted by State, county and id. A
    household hit k times keeps one copy with weight k x W/n, so the sample
    weights sum to W exactly."""
    h = household.sort_values(["state_fips", "county_fips", "household_id"]).reset_index(drop=True)
    w = h["household_weight"].to_numpy(dtype=float)
    total = w.sum()
    step = total / n
    start = np.random.default_rng(seed).uniform(0, step)
    index = np.searchsorted(np.cumsum(w), start + step * np.arange(n), side="right")
    hits = np.bincount(index, minlength=len(h))
    keep = hits > 0
    sample = h[keep].copy()
    sample["household_weight"] = hits[keep] * step
    w_kept = sample["household_weight"].to_numpy()
    info = {
        "draws": n,
        "households": int(keep.sum()),
        "households_hit_more_than_once": int((hits > 1).sum()),
        "seed": seed,
        "weight_total": float(total),
        "kish_effective_n_population": float(total**2 / (w**2).sum()),
        "kish_effective_n_sample": float(w_kept.sum() ** 2 / (w_kept**2).sum()),
    }
    return sample, info


def sample_dataset(release: Path, n: int, seed: int):
    from policyengine_us.data.dataset_schema import USSingleYearDataset

    with pd.HDFStore(release, "r") as store:
        tables = {name: store[name] for name in ENTITIES}
        year = int(store["_time_period"].iloc[0])
    household, info = pps_sample(tables["household"], n, seed)
    ids = set(household["household_id"])
    person = tables["person"][tables["person"]["person_household_id"].isin(ids)]
    subset = {
        "person": person,
        "household": tables["household"].set_index("household_id").loc[household["household_id"]].reset_index(),
    }
    subset["household"]["household_weight"] = household["household_weight"].to_numpy()
    for entity, link in LINKS.items():
        table = tables[entity]
        subset[entity] = table[table[f"{entity}_id"].isin(person[link].unique())]
    info["persons"] = int(len(person))
    info["release_time_period"] = year
    del tables
    gc.collect()
    return USSingleYearDataset(**subset, time_period=year), info


def microsim(dataset, reform):
    from policyengine.tax_benefit_models.us.legacy_inputs import (
        apply_legacy_input_renames_to_microsimulation,
    )
    from policyengine_us import Microsimulation

    sim = Microsimulation(dataset=dataset, reform=reform)
    apply_legacy_input_renames_to_microsimulation(sim)
    return sim


# ---------------------------------------------------------------------------
# Weighted statistics
# ---------------------------------------------------------------------------


def wmean(x, w) -> float:
    return float(np.sum(np.asarray(x) * w) / np.sum(w))


def wquantiles(x, w, qs) -> list[float]:
    order = np.argsort(x)
    x, w = np.asarray(x)[order], np.asarray(w)[order]
    cum = (np.cumsum(w) - 0.5 * w) / w.sum()
    return [float(np.interp(q, cum, x)) for q in qs]


def bootstrap_se(stat, cluster: np.ndarray, reps: int, seed: int, *arrays) -> float:
    """Standard error of ``stat(*arrays, multiplicity)`` resampling households
    with replacement (an approximation for a systematic sample)."""
    if reps < 2:
        raise ValueError("bootstrap reps must be at least 2")
    rng = np.random.default_rng(seed)
    clusters, inverse = np.unique(cluster, return_inverse=True)
    values = []
    for _ in range(reps):
        draws = np.bincount(rng.integers(0, len(clusters), len(clusters)), minlength=len(clusters))
        values.append(stat(*arrays, draws[inverse]))
    return float(np.std(values, ddof=1))


def _weighted_mean_stat(r, w, m):
    return np.sum(r * w * m) / np.sum(w * m)


def _ratio_of_totals_stat(line, guide, w, m):
    return np.sum(line * w * m) / np.sum(guide * w * m)


# ---------------------------------------------------------------------------
# Line summary
# ---------------------------------------------------------------------------


def unit_frame(sim, year: int, unit: str) -> pd.DataFrame:
    from policyengine_core.periods import period as make_period

    params = sim.tax_benefit_system.parameters
    if not hr.in_effect(params, year):
        raise ValueError(f"year {year} is before the reform takes effect ({hr.FIRST_YEAR})")
    per = make_period(str(year))
    pop = sim.populations[unit]
    calc = lambda v: np.asarray(sim.calculate(v, year))  # noqa: E731
    size_var = "spm_unit_size" if unit == "spm_unit" else "tax_unit_size"
    frame = pd.DataFrame(
        {
            "line": calc(f"{unit}_fpg"),
            "size": calc(size_var),
            "weight": calc(f"{unit}_weight"),
            "state": np.asarray(pop.household("state_code_str", per)),
            "household": np.asarray(pop.household("household_id", per)),
        }
    )
    county = np.asarray(pop.household("county_fips", per))
    state_group = np.asarray(pop.household("state_group_str", per))
    frame["guideline"] = hr.guideline(params, year, state_group, frame["size"].to_numpy())
    # Compute the unfloored basket directly in float64 using the same formula
    # program_line() applies before np.maximum(total, floor), so float32
    # rounding of sim.calculate(f"{unit}_fpg") cannot hide units at the floor.
    parts = hr.line_components(
        params,
        year,
        county,
        frame["size"].to_numpy(),
        hr._members_of(pop, unit, per),
    )
    frame["unfloored"] = sum(parts.values())
    frame["at_floor"] = frame["unfloored"] <= frame["guideline"]
    frame["ratio"] = frame["line"] / frame["guideline"]
    if unit == "spm_unit":
        for component in hr.COMPONENTS:
            frame[component] = parts[component]
    return frame


def _share_allowed(mask: np.ndarray, hh: np.ndarray, min_cell: int) -> bool:
    """True when both the matching cell and its complement are either empty or
    supported by at least ``min_cell`` distinct sample households."""
    mask = np.asarray(mask, dtype=bool)
    n_hit = int(pd.unique(hh[mask]).size)
    n_miss = int(pd.unique(hh[~mask]).size)
    return not small_gap(n_hit, min_cell) and not small_gap(n_miss, min_cell)


def summarize_line(frame: pd.DataFrame, unit: str, min_cell: int, reps: int) -> dict:
    w = frame["weight"].to_numpy()
    pw = w * frame["size"].to_numpy()
    r = frame["ratio"].to_numpy()
    hh = frame["household"].to_numpy()
    total_hh = int(pd.unique(hh).size)
    if total_hh < min_cell:
        raise ValueError(f"{unit} sample has {total_hh} distinct households, below min_cell={min_cell}")
    unfloored = frame["unfloored"].to_numpy(dtype=float)
    guide = frame["guideline"].to_numpy(dtype=float)
    line_arr = frame["line"].to_numpy(dtype=float)
    at_floor = frame["at_floor"].to_numpy(dtype=bool)
    floor_hh = int(pd.unique(hh[at_floor]).size)
    # Count households with a strictly positive floor lift (guide > unfloored)
    # and households strictly above the floor (unfloored > guide or line > guide).
    lift_hh = int(pd.unique(hh[(guide - unfloored) > 1e-6]).size)
    above_hh = int(pd.unique(hh[(unfloored - guide) > 1e-6]).size)
    line_above_hh = int(pd.unique(hh[(line_arr - guide) > 1e-6]).size)
    above_small = small_gap(above_hh, min_cell) or small_gap(line_above_hh, min_cell)

    # Distinct HHS statutory guideline regions (CONTIGUOUS_US, AK, HI): if any
    # region present in the sample has 1..(min_cell-1) households, dollar means
    # (line_mean, guideline_mean, components_mean) and ratio_of_totals weight
    # that region differently from mean_ratio_unit_weighted and could expose it.
    state_arr = frame["state"].to_numpy().astype(str)
    region_arr = np.where(np.isin(state_arr, ("AK", "HI")), state_arr, "CONTIGUOUS_US")
    region_small = any(
        small_gap(int(pd.unique(hh[region_arr == reg]).size), min_cell)
        for reg in np.unique(region_arr)
    )

    sizes = np.minimum(frame["size"].to_numpy().round().astype(int), 9)
    unique_sizes = sorted(int(s) for s in np.unique(sizes))
    size_hh = {s: int(pd.unique(hh[sizes == s]).size) for s in unique_sizes}
    size_units = {s: int((sizes == s).sum()) for s in unique_sizes}
    # Complementary size suppression: national unit-weighted (U) and person-
    # weighted (P) means give two independent linear equations across size bins.
    # Whenever any size bin is suppressed, absorb shown bins until the suppressed
    # set spans at least min_cell households AND at least 3 size bins (or all
    # bins). If only 2 distinct sizes exist and one is < min_cell, also withhold
    # person-weighted/dollar totals so 2 equations cannot solve 2 unknowns.
    suppressed_sizes = {s for s in unique_sizes if size_hh[s] < min_cell}
    two_size_small = len(unique_sizes) == 2 and bool(suppressed_sizes)
    while suppressed_sizes and len(suppressed_sizes) < len(unique_sizes):
        suppressed_hh = int(pd.unique(hh[np.isin(sizes, list(suppressed_sizes))]).size)
        if suppressed_hh >= min_cell and len(suppressed_sizes) >= 3:
            break
        next_size = min(
            (s for s in unique_sizes if s not in suppressed_sizes),
            key=lambda s: (size_hh[s], size_units[s], s),
        )
        suppressed_sizes.add(next_size)
    if above_small:
        suppressed_sizes = set(unique_sizes)

    show_unit_ratio = not above_small
    show_person_ratio = (not above_small) and (not two_size_small)
    show_dollar_totals = (not above_small) and (not region_small) and (not two_size_small)

    out = {
        "units": int(len(frame)),
        "mean_ratio_unit_weighted": wmean(r, w) if show_unit_ratio else None,
        "mean_ratio_unit_weighted_se": bootstrap_se(_weighted_mean_stat, hh, reps, 1, r, w)
        if show_unit_ratio
        else None,
        "mean_ratio_person_weighted": wmean(r, pw) if show_person_ratio else None,
        "mean_ratio_person_weighted_se": bootstrap_se(_weighted_mean_stat, hh, reps, 2, r, pw)
        if show_person_ratio
        else None,
        "ratio_of_totals": float(np.sum(line_arr * w) / np.sum(guide * w))
        if show_dollar_totals
        else None,
        "ratio_of_totals_se": bootstrap_se(_ratio_of_totals_stat, hh, reps, 3, line_arr, guide, w)
        if show_dollar_totals
        else None,
        "percentiles_unit_weighted": dict(
            zip(
                ["p10", "p25", "p50", "p75", "p90"],
                wquantiles(r, w, [0.1, 0.25, 0.5, 0.75, 0.9]) if show_unit_ratio else [None] * 5,
            )
        ),
        "sample_households_at_floor": floor_hh,
        "share_at_floor_unit_weighted": wmean(at_floor, w)
        if _share_allowed(at_floor, hh, min_cell)
        else None,
    }
    out["by_size"] = {
        ("9+" if s == 9 else str(s)): {
            "units": size_units[s],
            "sample_households": size_hh[s],
            "mean_ratio_unit_weighted": wmean(r[sizes == s], w[sizes == s])
            if s not in suppressed_sizes
            else None,
        }
        for s in unique_sizes
    }
    if unit == "spm_unit":
        # Withhold unfloored component means if dollar totals are suppressed
        # (region_small / two_size_small / above_small) OR if either the floor
        # set or the strictly-positive-floor-lift set has 1..(min_cell-1)
        # households, preventing reconstruction of small-cell floor lifts.
        floor_gap_ok = (not small_gap(floor_hh, min_cell)) and (not small_gap(lift_hh, min_cell))
        if (not show_dollar_totals) or (not floor_gap_ok):
            suppressed_comps = set(hr.COMPONENTS)
        else:
            comp_nz_mask = {c: np.abs(frame[c].to_numpy()) > 1e-6 for c in hr.COMPONENTS}
            comp_nz_hh = {c: int(pd.unique(hh[comp_nz_mask[c]]).size) for c in hr.COMPONENTS}
            suppressed_comps = {c for c in hr.COMPONENTS if small_gap(comp_nz_hh[c], min_cell)}
            # When lift_hh == 0, line_mean == sum(components) identically, so
            # subtracting published components from line_mean recovers the sum
            # of suppressed components; apply complementary suppression until
            # their union has at least min_cell distinct nonzero households.
            if lift_hh == 0 and suppressed_comps:
                while len(suppressed_comps) < len(hr.COMPONENTS):
                    union_mask = np.zeros(len(frame), dtype=bool)
                    for c in suppressed_comps:
                        union_mask |= comp_nz_mask[c]
                    if int(pd.unique(hh[union_mask]).size) >= min_cell:
                        break
                    candidates = [
                        c for c in hr.COMPONENTS if c not in suppressed_comps and comp_nz_hh[c] > 0
                    ]
                    if not candidates:
                        break
                    next_comp = min(candidates, key=lambda c: (comp_nz_hh[c], wmean(frame[c], w), c))
                    suppressed_comps.add(next_comp)
        out["components_mean_dollars_unit_weighted"] = {
            c: (None if c in suppressed_comps else wmean(frame[c], w)) for c in hr.COMPONENTS
        }
        out["guideline_mean_dollars_unit_weighted"] = wmean(guide, w) if show_dollar_totals else None
        out["line_mean_dollars_unit_weighted"] = wmean(line_arr, w) if show_dollar_totals else None
        housing_zero = frame["housing"].to_numpy() <= 0
        out["share_housing_zero_unit_weighted"] = (
            wmean(housing_zero, w) if _share_allowed(housing_zero, hh, min_cell) else None
        )
    state_groups = {}
    for i, (state, g) in enumerate(frame.groupby("state")):
        n_households = int(g["household"].nunique())
        gpw = (g["weight"] * g["size"]).to_numpy()
        state_groups[state] = (i, g, n_households, gpw, float(gpw.sum() / pw.sum()))
    all_states = sorted(state_groups)
    if above_small:
        pooled_states = set(all_states)
    else:
        pooled_states = {s for s in all_states if state_groups[s][2] < min_cell}
        # Complementary suppression: if pooled States together have
        # 1..(min_cell-1) households, subtracting displayed State shares/means
        # from national totals would recover the pooled group. Absorb the
        # smallest remaining shown State(s) until the pooled group reaches at
        # least min_cell households.
        while pooled_states and len(pooled_states) < len(all_states):
            pooled_hh_now = sum(state_groups[s][2] for s in pooled_states)
            if pooled_hh_now >= min_cell:
                break
            next_state = min(
                (s for s in all_states if s not in pooled_states),
                key=lambda s: (state_groups[s][2], state_groups[s][4], s),
            )
            pooled_states.add(next_state)
    states = {}
    for state in all_states:
        i, g, n_households, gpw, share = state_groups[state]
        is_shown = state not in pooled_states
        states[state] = {
            "sample_households": n_households,
            "person_weight_share": share if is_shown else None,
            "mean_ratio_person_weighted": wmean(g["ratio"], gpw) if is_shown else None,
            "se": bootstrap_se(_weighted_mean_stat, g["household"].to_numpy(), reps, 100 + i, g["ratio"].to_numpy(), gpw)
            if is_shown
            else None,
        }
    shown = {s: v for s, v in states.items() if v["mean_ratio_person_weighted"] is not None}
    means = np.array([v["mean_ratio_person_weighted"] for v in shown.values()])
    shares = np.array([v["person_weight_share"] for v in shown.values()])
    pooled = frame[frame["state"].isin(pooled_states)]
    pooled_hh = int(pooled["household"].nunique()) if len(pooled) else 0
    pooled_ok = (not above_small) and (pooled_hh >= min_cell)
    pooled_pw = (pooled["weight"] * pooled["size"]).to_numpy() if len(pooled) else np.array([])
    out["by_state"] = dict(sorted(states.items()))
    out["state_spread"] = {
        "states_shown": len(shown),
        "states_pooled": len(states) - len(shown),
        "pooled_sample_households": pooled_hh,
        "pooled_person_weight_share": float(pooled_pw.sum() / pw.sum()) if pooled_ok else None,
        "pooled_mean_ratio_person_weighted": wmean(pooled["ratio"], pooled_pw) if pooled_ok else None,
        "p10_across_states_person_weighted": wquantiles(means, shares, [0.1])[0] if len(shown) else None,
        "p90_across_states_person_weighted": wquantiles(means, shares, [0.9])[0] if len(shown) else None,
        "min": float(means.min()) if len(shown) else None,
        "min_state": min(shown, key=lambda s: shown[s]["mean_ratio_person_weighted"]) if len(shown) else None,
        "max": float(means.max()) if len(shown) else None,
        "max_state": max(shown, key=lambda s: shown[s]["mean_ratio_person_weighted"]) if len(shown) else None,
        "lowest": sorted(shown, key=lambda s: shown[s]["mean_ratio_person_weighted"])[:3],
        "highest": sorted(shown, key=lambda s: shown[s]["mean_ratio_person_weighted"])[-3:][::-1],
    }
    return out


def lookup_diagnostics(sim, year: int, min_cell: int) -> dict:
    """Person-weighted shares of members whose price comes from a coarser
    geography than their county, or is zero. Shares resting on between 1 and
    ``min_cell`` - 1 sample households (or whose denominator has fewer than
    ``min_cell`` sample households) are withheld (None)."""
    from policyengine_core.periods import period as make_period

    per = make_period(str(year))
    t = get_tables()
    person = sim.populations["person"]
    w = np.asarray(sim.calculate("person_weight", year))
    hh = np.asarray(person.household("household_id", per))
    county = pd.Index(np.asarray(person.household("county_fips", per)).astype(str)).str.zfill(5)
    state = np.asarray(person.household("state_code_str", per)).astype(str)

    def share(mask, among):
        among = np.asarray(among, dtype=bool)
        if not np.any(among):
            return None
        n_among = int(pd.unique(hh[among]).size)
        if n_among < min_cell or not _share_allowed(mask[among], hh[among], min_cell):
            return None
        return float(np.sum(w * (mask & among)) / np.sum(w * among))

    def share_pair(m1, m2, among):
        """Publish two mutually exclusive fallback shares within ``among``,
        guarding their complementary cell ``(~m1 & ~m2) & among`` so subtracting
        both shares from 1 cannot expose 1..(min_cell-1) households."""
        s1 = share(m1, among)
        s2 = share(m2, among)
        if s1 is not None and s2 is not None:
            comp_hh = int(pd.unique(hh[(~m1) & (~m2) & among]).size)
            if small_gap(comp_hh, min_cell):
                s2 = None
        return s1, s2

    child = np.asarray(sim.calculate("hr1428_child_care_member", year)).astype(bool)
    age = np.asarray(person("age", per))
    cc_county_row = county.isin(t.child_care_county.index)
    cc_state_row = np.isin(state, t.child_care_state.index)
    cc_national = ~cc_county_row & ~cc_state_row
    group = np.where(age < 2, "infant", np.where(age < 3, "toddler", "preschool"))
    center_share = float(hr._p(sim.tax_benefit_system.parameters, year).child_care.center_share)
    c_vals, s_vals = {}, {}
    for setting in ("center", "home"):
        cv = np.full(len(age), np.nan)
        sv = np.full(len(age), np.nan)
        for g in ("infant", "toddler", "preschool"):
            pick = group == g
            if not np.any(pick):
                continue
            col = f"{setting}_{g}_weekly"
            cv[pick] = hr._lookup(t.child_care_county[col], county[pick])
            sv[pick] = hr._lookup(t.child_care_state[col], pd.Index(state[pick]))
        c_vals[setting], s_vals[setting] = cv, sv
    center_uses_state = np.isnan(c_vals["center"]) & ~np.isnan(s_vals["center"])
    home_uses_state = np.isnan(c_vals["home"]) & ~np.isnan(s_vals["home"])
    home_falls_to_center = np.isnan(c_vals["home"]) & np.isnan(s_vals["home"])
    cc_state_fallback = np.zeros(len(age), dtype=bool)
    if center_share > 0:
        cc_state_fallback |= center_uses_state
    if center_share < 1:
        cc_state_fallback |= home_uses_state | (home_falls_to_center & center_uses_state)
    cc_state_fallback &= ~cc_national
    medicare = np.asarray(sim.calculate("hr1428_medicare_member", year)).astype(bool)
    ma_county = county.isin(t.ma_pd_county.index)
    ma_state = np.isin(state, t.ma_pd_state.index)
    non_esi = np.asarray(sim.calculate("hr1428_non_esi_member", year)).astype(bool)
    premium = np.asarray(sim.calculate("hr1428_benchmark_premium", year))
    cc_s, cc_n = share_pair(cc_state_fallback, cc_national, child)
    ma_s, ma_n = share_pair(~ma_county & ma_state, ~ma_county & ~ma_state, medicare)
    return {
        "child_care_members_on_state_price": cc_s,
        "child_care_members_on_national_price": cc_n,
        "medicare_members_on_state_ma_pd_price": ma_s,
        "medicare_members_with_no_ma_pd_price": ma_n,
        "non_esi_members_with_zero_benchmark_premium": share(premium <= 0, non_esi),
    }


# ---------------------------------------------------------------------------
# Reach check
# ---------------------------------------------------------------------------


def program_totals(sim, year: int) -> dict[str, np.ndarray]:
    out = {}
    for name in (*DOLLARS, *COUNTS, NET_INCOME):
        out[name] = np.asarray(sim.calculate(name, year, map_to="household")).astype(float)
    out["_weight"] = np.asarray(sim.calculate("household_weight", year))
    out["_household"] = np.asarray(sim.calculate("household_id", year))
    out["_state"] = np.asarray(sim.calculate("state_code_str", year)).astype(str)
    return out


# Runs in the order their totals are published; see reach_tables. A and B
# come before H because B - A is what the reach check is for; H is shown for
# scale and is the first to be withheld.
RUNS = {
    "baseline": "Baseline",
    "flat": "A: flat structural",
    "parametric": "B: parametric",
    "household_line": "H: household line",
}


def small_gap(n: int, min_cell: int) -> bool:
    return 0 < n < min_cell


@lru_cache(maxsize=8)
def _integer_contrasts(m: int) -> np.ndarray:
    """All reduced nonzero integer contrast vectors in {-3, -2, -1, 0, 1, 2, 3}^m
    (up to sign and GCD), normalized to unit L2 norm."""
    rows = []
    for vec in product((-3, -2, -1, 0, 1, 2, 3), repeat=m):
        nz = [x for x in vec if x != 0]
        if not nz or nz[0] < 0:
            continue
        if math.gcd(*(abs(x) for x in nz)) != 1:
            continue
        v = np.asarray(vec, dtype=float)
        rows.append(v / float(np.linalg.norm(v)))
    return np.asarray(rows, dtype=float)


def _nullspace_vectors(rows: np.ndarray, tuples=None) -> list[np.ndarray]:
    """Exact orthogonal unit vectors to (m - 1)-tuples of ``rows`` (m in 2..4)."""
    m = rows.shape[1]
    out: list[np.ndarray] = []
    if m == 2:
        idx_iter = [(i,) for i in range(len(rows))] if tuples is None else tuples
        for (i,) in idx_iter:
            r = rows[i]
            c = np.array([-r[1], r[0]], dtype=float)
            n = float(np.linalg.norm(c))
            if n > 1e-12:
                out.append(c / n)
    elif m == 3:
        idx_iter = combinations(range(len(rows)), 2) if tuples is None else tuples
        for i, j in idx_iter:
            c = np.cross(rows[i], rows[j])
            n = float(np.linalg.norm(c))
            if n > 1e-12:
                out.append(c / n)
    elif m == 4:
        idx_iter = combinations(range(len(rows)), 3) if tuples is None else tuples
        for i, j, k in idx_iter:
            sub = rows[[i, j, k]]
            c = np.array(
                [
                    np.linalg.det(sub[:, [1, 2, 3]]),
                    -np.linalg.det(sub[:, [0, 2, 3]]),
                    np.linalg.det(sub[:, [0, 1, 3]]),
                    -np.linalg.det(sub[:, [0, 1, 2]]),
                ],
                dtype=float,
            )
            n = float(np.linalg.norm(c))
            if n > 1e-12:
                out.append(c / n)
    return out


def _unique_unit_directions(matrix: np.ndarray) -> np.ndarray:
    """Project nonzero rows onto the unit sphere (canonical sign) and return
    distinct directions sorted by descending frequency so collinear families
    collapse to one representative direction."""
    norms = np.linalg.norm(matrix, axis=1)
    nz = norms > 1e-12
    if not np.any(nz):
        return np.empty((0, matrix.shape[1]), dtype=float)
    unit = matrix[nz] / norms[nz, None]
    # Canonicalize sign: first entry with |v| > 1e-9 is positive.
    first_nz = np.argmax(np.abs(unit) > 1e-9, axis=1)
    signs = np.where(unit[np.arange(len(unit)), first_nz] < 0, -1.0, 1.0)
    unit = unit * signs[:, None]
    rounded = np.round(unit, 7)
    _, idx, freq = np.unique(rounded, axis=0, return_index=True, return_counts=True)
    order = np.argsort(-freq)
    return unit[idx[order]]


def _has_small_linear_contrast(matrix: np.ndarray, min_cell: int) -> bool:
    """True when any checked linear combination of published run totals
    (reduced integer contrasts plus hyperplanes spanned by projective unit
    directions) rests on between 1 and ``min_cell`` - 1 households."""
    m = matrix.shape[1]
    row_tol = np.maximum(1e-6, 1e-9 * np.linalg.norm(matrix, axis=1))
    candidates = [_integer_contrasts(m)]
    if m >= 2:
        dirs = _unique_unit_directions(matrix)
        if len(dirs) >= m - 1:
            if len(dirs) <= 25:
                vecs = _nullspace_vectors(dirs)
            else:
                vecs = _nullspace_vectors(dirs[:18])
                rng = np.random.default_rng(0)
                sampled = [tuple(rng.choice(len(dirs), size=m - 1, replace=False)) for _ in range(400)]
                vecs.extend(_nullspace_vectors(dirs, tuples=sampled))
            if vecs:
                candidates.append(np.asarray(vecs, dtype=float))
    all_c = np.vstack(candidates)
    counts = np.sum(np.abs(matrix @ all_c.T) > row_tol[:, None], axis=0)
    return any(small_gap(int(n), min_cell) for n in counts)


def reach_tables(runs: dict[str, dict], reps: int, min_cell: int) -> dict:
    """Program totals under each run, and B - A with its bootstrap SE.

    Totals are published run by run in the order of ``runs``. A run's total
    for a program is withheld (None) when publishing it alongside already-
    published runs allows any checked linear contrast (a single total, a
    pairwise difference, or a multi-run contrast such as B - A - H + baseline)
    to isolate between 1 and ``min_cell`` - 1 sample households. B - A is
    shown only when both totals are. Counts of differing households are always
    written."""
    names = list(runs)
    first = runs[names[0]]
    for run in runs.values():
        assert np.array_equal(run["_household"], first["_household"])
    w, hh = first["_weight"], first["_household"]
    if int(pd.unique(hh).size) < min_cell:
        raise ValueError(f"reach sample has {int(pd.unique(hh).size)} distinct households, below min_cell={min_cell}")
    out = {}
    for name in (*DOLLARS, *COUNTS):
        differing = {
            f"{x}_vs_{y}": int(np.sum(np.abs(runs[y][name] - runs[x][name]) > 1e-6))
            for i, x in enumerate(names)
            for y in names[i + 1 :]
        }
        published, totals = [], {}
        for run_name in names:
            cand = [*published, run_name]
            mat = np.column_stack([runs[r][name] for r in cand])
            ok = not _has_small_linear_contrast(mat, min_cell)
            totals[run_name] = float(np.sum(runs[run_name][name] * w)) if ok else None
            if ok:
                published.append(run_name)
        diff = runs["parametric"][name] - runs["flat"][name]
        shown = totals["flat"] is not None and totals["parametric"] is not None
        out[name] = {
            "label": DOLLARS.get(name) or COUNTS[name],
            "unit": "dollars" if name in DOLLARS else "persons",
            "totals": totals,
            "b_minus_a": float(np.sum(diff * w)) if shown else None,
            "b_minus_a_se": bootstrap_se(lambda d, w, m: np.sum(d * w * m), hh, reps, 4, diff, w)
            if shown and differing["flat_vs_parametric"]
            else None,
            "households_differing": differing,
        }
        moved = np.abs(diff) > 1e-6
        if moved.any():
            states = pd.Series(first["_state"][moved]).value_counts().to_dict()
            log(f"reach {name}: {int(moved.sum())} households differ (B - A); by State {states}")
    return out


def households_differing(a: dict, b: dict, min_cell: int = 10, name: str = NET_INCOME) -> dict:
    diff = np.abs(b[name] - a[name]) > 1e-6
    ok = _share_allowed(diff, a["_household"], min_cell)
    return {
        "households": int(diff.sum()),
        "weighted_share": float(np.sum(a["_weight"] * diff) / a["_weight"].sum()) if ok else None,
    }


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def fmt_total(value: float, unit: str) -> str:
    if unit == "dollars":
        return f"${value / 1e9:,.2f}B"
    return f"{value / 1e6:,.2f}M"


def total_cell(value, unit: str) -> str:
    return "withheld" if value is None else fmt_total(value, unit)


def measure_gap(unit: dict) -> float | None:
    values = [
        unit[k]
        for k in ("mean_ratio_unit_weighted", "mean_ratio_person_weighted", "ratio_of_totals")
        if unit[k] is not None
    ]
    return (max(values) - min(values)) if len(values) >= 2 else None


def fmt_ratio_se(value, se) -> str:
    return "withheld" if value is None else f"{value:.3f} (SE {se:.3f})"


def fmt_ratio2(value) -> str:
    return "withheld" if value is None else f"{value:.2f}"


def state_list(unit: dict, states: list[str]) -> str:
    rows = unit["by_state"]
    return ", ".join(
        f"{s} {rows[s]['mean_ratio_person_weighted']:.2f} (SE {rows[s]['se']:.2f})" for s in states
    )


def diff_cell(v: dict) -> str:
    if v["b_minus_a"] is None:
        return "withheld"
    if v["households_differing"]["flat_vs_parametric"] == 0:
        return "none (no sampled household differs)"
    return f"{fmt_total(v['b_minus_a'], v['unit'])} ({fmt_total(v['b_minus_a_se'], v['unit'])})"


def fmt_share(value) -> str:
    return "withheld" if value is None else f"{value:.1%}"


def fmt_dollars(value) -> str:
    return "withheld" if value is None else f"${value:,.0f}"


def markdown(result: dict) -> str:
    s, t, info = result["spm_unit"], result["tax_unit"], result["sample"]
    headline_str = (
        "withheld"
        if s["mean_ratio_unit_weighted"] is None
        else f"{s['mean_ratio_unit_weighted']:.2f} (SE {s['mean_ratio_unit_weighted_se']:.2f})"
    )
    gap = measure_gap(s)
    gap_note = (
        f"; the shown measures below differ by at most {gap:.3f} for SPM units"
        if gap is not None
        else ""
    )
    lines = [
        f"# H.R. 1428 household line: Microcosm sample, {result['year']}",
        "",
        f"Generated by `scripts/hr1428_sample_run.py` on {result['generated_utc']} "
        f"(commit {result['provenance']['git_commit'][:7]}, policyengine-us "
        f"{result['provenance']['policyengine_us']}). Every figure is a weighted aggregate "
        "over a sample of PolicyEngine's Microcosm data; none comes from Fiscal Lab or was fitted to it.",
        "",
        "## Sample",
        "",
        f"- {info['draws']:,} systematic PPS draws from the Microcosm US {info['release_time_period']} "
        f"release, projected to {result['year']} by policyengine-us ({info['households']:,} distinct "
        f"households, {info['persons']:,} persons; households drawn twice or more: "
        f"{info['households_hit_more_than_once']}).",
        f"- Kish effective sample size: {info['kish_effective_n_sample']:,.0f} "
        f"(the full file's is {info['kish_effective_n_population']:,.0f}).",
        "- Standard errors resample households with replacement, "
        f"{result['bootstrap_reps']} replicates: an approximation for a systematic sample.",
        "",
        "## The line against today's guideline",
        "",
        f"**Headline: {headline_str}**, "
        "the mean of each SPM unit's line divided by today's guideline for its size, weighted by SPM units. "
        f"It is the measure the script logged from its first full-sample run (commit 2182a0b){gap_note}. "
        "The line uses an other basic goods factor of "
        f"{result['line_parameters']['other_basic_goods_factor']} on (I) and (II); the bill's minimum is 1.2. "
        f"Fiscal Lab's central line is about {FLAT_FACTOR} x the guideline nationally; its 1.54-2.54 is "
        "an uncertainty range (the low and high ends of its basket in each State), not a spread across "
        "States or households.",
        "",
        "| Measure | SPM units | Tax units |",
        "|---|---|---|",
    ]
    for key, label in (
        ("mean_ratio_unit_weighted", "Mean ratio, unit-weighted (headline for SPM units)"),
        ("mean_ratio_person_weighted", "Mean ratio, person-weighted"),
        ("ratio_of_totals", "Ratio of weighted totals"),
    ):
        lines.append(
            f"| {label} | {fmt_ratio_se(s[key], s[key + '_se'])} | {fmt_ratio_se(t[key], t[key + '_se'])} |"
        )
    lines.append(
        f"| Share at the floor (today's guideline) | {fmt_share(s['share_at_floor_unit_weighted'])} "
        f"| {fmt_share(t['share_at_floor_unit_weighted'])} |"
    )
    lines.append(
        f"| Sample households at the floor | {s['sample_households_at_floor']:,} "
        f"| {t['sample_households_at_floor']:,} |"
    )
    for p in ("p10", "p25", "p50", "p75", "p90"):
        lines.append(
            f"| Ratio, {p} | {fmt_ratio2(s['percentiles_unit_weighted'][p])} | {fmt_ratio2(t['percentiles_unit_weighted'][p])} |"
        )
    lines += [
        "",
        "### Components, SPM units (mean dollars per unit, unit-weighted)",
        "",
        f"`fcti` (I) and `housing` (II) include the other basic goods factor "
        f"({result['line_parameters']['other_basic_goods_factor']}).",
        "",
        "| Component | Mean |",
        "|---|---|",
    ]
    comp_vals = s["components_mean_dollars_unit_weighted"]
    for c, v in comp_vals.items():
        lines.append(f"| {c} | {fmt_dollars(v)} |")
    comp_sum = sum(comp_vals.values()) if all(v is not None for v in comp_vals.values()) else None
    lines += [
        f"| Sum before the floor | {fmt_dollars(comp_sum)} |",
        f"| Line after the floor | {fmt_dollars(s['line_mean_dollars_unit_weighted'])} |",
        f"| Today's guideline | {fmt_dollars(s['guideline_mean_dollars_unit_weighted'])} |",
        "",
        "### Lookups that fall back",
        "",
        "| Check | Share |",
        "|---|---|",
        f"| SPM units with no FMR (housing = $0), unit-weighted | {fmt_share(s['share_housing_zero_unit_weighted'])} |",
    ]
    for key, label in (
        ("child_care_members_on_state_price", "Members under 5 priced at the State median"),
        ("child_care_members_on_national_price", "Members under 5 priced at the national median"),
        ("medicare_members_on_state_ma_pd_price", "Medicare-eligible members on the State MA-PD median"),
        ("medicare_members_with_no_ma_pd_price", "Medicare-eligible members with no MA-PD price ($0)"),
        ("non_esi_members_with_zero_benchmark_premium", "Members in (V) with a $0 benchmark premium"),
    ):
        lines.append(f"| {label}, person-weighted | {fmt_share(result['lookups'][key])} |")
    lines += [
        "",
        "### By SPM unit size",
        "",
        "| Size | Units in sample | Sample households | Mean ratio |",
        "|---|---|---|---|",
    ]
    for size, v in s["by_size"].items():
        ratio = "withheld" if v["mean_ratio_unit_weighted"] is None else f"{v['mean_ratio_unit_weighted']:.2f}"
        lines.append(f"| {size} | {v['units']:,} | {v['sample_households']:,} | {ratio} |")
    sp = s["state_spread"]
    pooled_ratio = (
        "withheld"
        if sp["pooled_mean_ratio_person_weighted"] is None
        else f"{sp['pooled_mean_ratio_person_weighted']:.2f}"
    )
    if sp["states_shown"]:
        state_summary = (
            f"Weighting each of the {sp['states_shown']} States with at least {result['min_cell']} sample "
            "households by population, the 10th and 90th percentiles of State means (interpolated) are "
            f"{sp['p10_across_states_person_weighted']:.2f} and {sp['p90_across_states_person_weighted']:.2f}. "
            f"Lowest: {state_list(s, sp['lowest'])}; highest: {state_list(s, sp['highest'])}. "
            "Neighbouring extremes are often within sampling error of one another. The other "
            f"{sp['states_pooled']} States ({sp['pooled_sample_households']} sample households) are pooled: "
            f"{pooled_ratio}."
        )
    else:
        state_summary = (
            f"No individual State is shown under the {result['min_cell']}-household and complementary "
            f"suppression rules; all {sp['states_pooled']} States ({sp['pooled_sample_households']} sample "
            f"households) are pooled: {pooled_ratio}."
        )
    lines += [
        "",
        "## By State (SPM units, person-weighted)",
        "",
        state_summary,
        "",
        "| State | Sample households | Mean ratio (SE) |",
        "|---|---|---|",
    ]
    for state, v in s["by_state"].items():
        ratio = (
            "pooled"
            if v["mean_ratio_person_weighted"] is None
            else f"{v['mean_ratio_person_weighted']:.2f} ({v['se']:.2f})"
        )
        lines.append(f"| {state} | {v['sample_households']} | {ratio} |")
    if "reach" in result:
        reach = result["reach"]
        net = reach["net_income_households_differing_a_vs_b"]
        net_share = (
            "withheld"
            if net["weighted_share"] is None
            else f"{net['weighted_share']:.2%} of households, weighted"
        )
        lines += [
            "",
            "## Reach check",
            "",
            f"A = the structural reform in flat mode (each overridden line = {FLAT_FACTOR} x today's "
            f"guideline); B = the parametric `hr1428_poverty_line` (the guideline parameter x {FLAT_FACTOR}). "
            "B moves every guideline reader; A moves only the overridden variables and their readers, so "
            "B - A is what the readers left on today's guideline carry, for the programs listed. "
            "H = the household line. Medicaid and CHIP appear only as eligible-person counts.",
            "",
            f"Across all programs, {net['households']} sample households "
            f"({net_share}) have a different net income under B than "
            "under A. Programs whose benefits do not reach a listed total or net income would not show here. "
            "Each sampled household carries about the same weight, so neither a published total nor any "
            f"checked pairwise difference or multi-run linear contrast in this table rests on fewer than {result['min_cell']} "
            "sample households: a total is withheld when publishing it alongside totals to its left would "
            "allow a total, pairwise difference, or multi-run contrast to isolate fewer than that many "
            "sample households, and B - A is shown only when A and B both are. "
            "The last column counts the households whose total differs between A and B.",
            "",
            "These totals come from the 2024 release projected to the year by policyengine-us, not from the "
            "year runner's uprated year files, so their levels are not comparable with the full-year outputs.",
            "",
            "| Program | " + " | ".join(RUNS.values()) + " | B - A (SE) | Households differing, A vs B |",
            "|---|" + "---|" * len(RUNS) + "---|---|",
        ]
        for name, v in reach["programs"].items():
            cells = " | ".join(total_cell(v["totals"][run], v["unit"]) for run in RUNS)
            lines.append(
                f"| {v['label']} | {cells} | {diff_cell(v)} | {v['households_differing']['flat_vs_parametric']} |"
            )
    lines += [
        "",
        "## Run",
        "",
        f"- Microcosm release sha256 `{result['provenance']['release_sha256']}`; seed {info['seed']}.",
        f"- Wall time {result['run']['seconds']:,.0f} s; peak resident memory {result['run']['peak_rss_gb']:.1f} GB.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--release", type=Path, required=True, help="Microcosm US 2024 release .h5")
    parser.add_argument("--households", type=int, default=3000)
    parser.add_argument("--year", type=int, default=2031)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--min-cell", type=int, default=10)
    parser.add_argument("--bootstrap", type=int, default=500)
    parser.add_argument("--reach", action="store_true")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "hr1428_sample")
    args = parser.parse_args()
    if args.min_cell < 1:
        parser.error("--min-cell must be at least 1")
    if args.bootstrap < 2:
        parser.error("--bootstrap must be at least 2")
    if args.households < args.min_cell:
        parser.error("--households must be at least --min-cell")
    if args.households > 3000:
        parser.error("the brief caps the sample at 3,000 households")
    if not (FIRST_YEAR <= args.year <= LAST_YEAR):
        parser.error(f"--year must be between {FIRST_YEAR} and {LAST_YEAR}")

    started = time.time()
    log(f"sampling {args.households} households")
    dataset, info = sample_dataset(args.release, args.households, args.seed)
    log(f"sample: {info}")
    if info["households"] < args.min_cell:
        parser.error(
            f"sample has {info['households']} distinct households, below --min-cell {args.min_cell}"
        )

    sim = microsim(dataset, hr1428_household_line_reform())
    result = {"year": args.year, "sample": info, "min_cell": args.min_cell, "bootstrap_reps": args.bootstrap}
    for unit in ("spm_unit", "tax_unit"):
        frame = unit_frame(sim, args.year, unit)
        result[unit] = summarize_line(frame, unit, args.min_cell, args.bootstrap)
        log(f"{unit} done")
        del frame
    result["lookups"] = lookup_diagnostics(sim, args.year, args.min_cell)
    line_p = hr._p(sim.tax_benefit_system.parameters, args.year)
    result["line_parameters"] = {
        "other_basic_goods_factor": float(line_p.other_basic_goods_factor),
        "member_cap": int(line_p.member_cap),
    }

    if args.reach:
        from policyengine_core.reforms import Reform

        from fiscal_lab_comparison.reforms import hr1428_poverty_line

        household_line = program_totals(sim, args.year)
        del sim
        gc.collect()
        log("household line totals done; baseline run")
        sim = microsim(dataset, None)
        baseline = program_totals(sim, args.year)
        del sim
        gc.collect()
        log("flat structural run")
        sim = microsim(dataset, hr1428_household_line_reform(flat_factor=FLAT_FACTOR))
        flat = program_totals(sim, args.year)
        del sim
        gc.collect()
        log("parametric run")
        sim = microsim(dataset, Reform.from_dict(hr1428_poverty_line(FLAT_FACTOR), country_id="us"))
        parametric = program_totals(sim, args.year)

        runs = {"baseline": baseline, "flat": flat, "parametric": parametric, "household_line": household_line}
        assert list(runs) == list(RUNS)
        result["reach"] = {
            "programs": reach_tables(runs, args.bootstrap, args.min_cell),
            "net_income_households_differing_a_vs_b": households_differing(
                flat, parametric, min_cell=args.min_cell
            ),
            "net_income_households_differing_baseline_vs_a": households_differing(
                baseline, flat, min_cell=args.min_cell
            ),
        }
    del sim
    gc.collect()

    result["generated_utc"] = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())
    result["provenance"] = {
        "release_sha256": sha256(args.release),
        "git_commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip(),
        "git_dirty": bool(
            subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        ),
        "policyengine_us": metadata.version("policyengine-us"),
    }
    result["run"] = {
        "seconds": time.time() - started,
        "peak_rss_gb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    stem = f"{args.out}_{args.year}"
    json_text = json.dumps(result, indent=2, allow_nan=False) + "\n"
    md_text = markdown(result)
    Path(f"{stem}.json").write_text(json_text)
    Path(f"{stem}.md").write_text(md_text)
    log(f"wrote {stem}.json and {stem}.md")


if __name__ == "__main__":
    main()
