"""H.R. 1428's household line on a Microcosm sample: aggregates only.

Draws a systematic probability-proportional-to-size sample of at most
``--households`` households from the Microcosm US 2024 release (sorted by
State, county and household id, so every State is represented in proportion
to its weight), gives each sampled household the weight ``hits x W / n``, and
computes for ``--year``:

1. The line/guideline ratio for every SPM unit and tax unit: weighted national
   mean (by unit, by person, and as a ratio of totals), percentiles, the share
   of units at the floor, the mean of each component, the ratio by unit size,
   and each State's person-weighted mean (States with fewer than
   ``--min-cell`` sample households are pooled, not shown).
2. With ``--reach``: program totals under the structural reform in its
   diagnostic flat mode (every overridden line = 1.97 x today's guideline)
   against the repository's parametric ``hr1428_poverty_line`` (the guideline
   parameter x 1.97). The two differ only through guideline readers the
   structural reform leaves alone. Medicaid and CHIP appear as eligible-person
   counts, never dollars. The same totals under the household line are
   reported beside them, with the baseline for scale.

Every number written is a weighted aggregate. Nothing record-level leaves
memory. Run from the repository root:

    .venv/bin/python scripts/hr1428_sample_run.py --release PATH/populace_us_2024.h5 --reach
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import resource
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fiscal_lab_comparison.hr1428_line import hr1428_household_line_reform  # noqa: E402
from fiscal_lab_comparison.hr1428_line import reform as hr  # noqa: E402

DEFAULT_RELEASE = (
    ROOT
    / "data/microcosm/releases/microcosm-us-2024-national"
    / "populace-us-2024-spm-20260915/populace_us_2024.h5"
)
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
FLAT_FACTOR = 1.97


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
    subset = {"person": person, "household": tables["household"].set_index("household_id")
              .loc[household["household_id"]].reset_index()}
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
    """Standard error of ``stat(*arrays)`` resampling households with
    replacement (an approximation for a systematic sample)."""
    rng = np.random.default_rng(seed)
    clusters, inverse = np.unique(cluster, return_inverse=True)
    values = []
    for _ in range(reps):
        draws = np.bincount(rng.integers(0, len(clusters), len(clusters)), minlength=len(clusters))
        mult = draws[inverse]
        values.append(stat(*arrays, mult))
    return float(np.std(values, ddof=1))


# ---------------------------------------------------------------------------
# Line summary
# ---------------------------------------------------------------------------


def unit_frame(sim, year: int, unit: str) -> pd.DataFrame:
    from policyengine_core.periods import period as make_period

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
    state_group = np.asarray(pop.household("state_group_str", per))
    frame["guideline"] = hr.guideline(sim.tax_benefit_system.parameters, year, state_group, frame["size"].to_numpy())
    frame["ratio"] = frame["line"] / frame["guideline"]
    if unit == "spm_unit":
        for component in hr.COMPONENTS:
            frame[component] = calc(f"hr1428_spm_unit_{component}")
    return frame


def summarize_line(frame: pd.DataFrame, unit: str, min_cell: int, reps: int) -> dict:
    w = frame["weight"].to_numpy()
    pw = w * frame["size"].to_numpy()
    r = frame["ratio"].to_numpy()
    hh = frame["household"].to_numpy()

    def unit_mean(r, w, m):
        return np.sum(r * w * m) / np.sum(w * m)

    def ratio_of_totals(line, guide, w, m):
        return np.sum(line * w * m) / np.sum(guide * w * m)

    out = {
        "units": int(len(frame)),
        "mean_ratio_unit_weighted": wmean(r, w),
        "mean_ratio_unit_weighted_se": bootstrap_se(unit_mean, hh, reps, 1, r, w),
        "mean_ratio_person_weighted": wmean(r, pw),
        "mean_ratio_person_weighted_se": bootstrap_se(unit_mean, hh, reps, 2, r, pw),
        "ratio_of_totals": float(np.sum(frame["line"] * w) / np.sum(frame["guideline"] * w)),
        "ratio_of_totals_se": bootstrap_se(
            ratio_of_totals, hh, reps, 3, frame["line"].to_numpy(), frame["guideline"].to_numpy(), w
        ),
        "percentiles_unit_weighted": dict(
            zip(["p10", "p25", "p50", "p75", "p90"], wquantiles(r, w, [0.1, 0.25, 0.5, 0.75, 0.9]))
        ),
        "share_at_floor_unit_weighted": wmean(r <= 1 + 1e-9, w),
    }
    sizes = np.minimum(frame["size"].to_numpy().round().astype(int), 9)
    out["by_size"] = {
        ("9+" if s == 9 else str(s)): {
            "units": int((sizes == s).sum()),
            "mean_ratio_unit_weighted": wmean(r[sizes == s], w[sizes == s]),
        }
        for s in sorted(np.unique(sizes))
    }
    if unit == "spm_unit":
        out["components_mean_dollars_unit_weighted"] = {
            c: wmean(frame[c], w) for c in hr.COMPONENTS
        }
        out["guideline_mean_dollars_unit_weighted"] = wmean(frame["guideline"], w)
        out["line_mean_dollars_unit_weighted"] = wmean(frame["line"], w)
    states = {}
    for state, g in frame.groupby("state"):
        n_households = int(g["household"].nunique())
        states[state] = {
            "sample_households": n_households,
            "person_weight_share": float(np.sum(g["weight"] * g["size"]) / pw.sum()),
            "mean_ratio_person_weighted": wmean(g["ratio"], g["weight"] * g["size"])
            if n_households >= min_cell
            else None,
        }
    shown = {s: v for s, v in states.items() if v["mean_ratio_person_weighted"] is not None}
    means = np.array([v["mean_ratio_person_weighted"] for v in shown.values()])
    shares = np.array([v["person_weight_share"] for v in shown.values()])
    pooled = frame[frame["state"].isin([s for s in states if s not in shown])]
    out["by_state"] = dict(sorted(states.items()))
    out["state_spread"] = {
        "states_shown": len(shown),
        "states_pooled": len(states) - len(shown),
        "pooled_sample_households": int(pooled["household"].nunique()),
        "pooled_mean_ratio_person_weighted": wmean(pooled["ratio"], pooled["weight"] * pooled["size"])
        if len(pooled)
        else None,
        "min": float(means.min()),
        "min_state": min(shown, key=lambda s: shown[s]["mean_ratio_person_weighted"]),
        "max": float(means.max()),
        "max_state": max(shown, key=lambda s: shown[s]["mean_ratio_person_weighted"]),
        "p10_across_states_person_weighted": wquantiles(means, shares, [0.1])[0],
        "p90_across_states_person_weighted": wquantiles(means, shares, [0.9])[0],
    }
    return out


# ---------------------------------------------------------------------------
# Reach check
# ---------------------------------------------------------------------------


def program_totals(sim, year: int) -> dict[str, np.ndarray]:
    out = {}
    for name in (*DOLLARS, *COUNTS):
        out[name] = np.asarray(sim.calculate(name, year, map_to="household")).astype(float)
    out["_weight"] = np.asarray(sim.calculate("household_weight", year))
    out["_household"] = np.asarray(sim.calculate("household_id", year))
    return out


def compare_totals(a: dict, b: dict, reps: int) -> dict:
    """Weighted totals under a and b, their difference, and its bootstrap SE."""
    assert np.array_equal(a["_household"], b["_household"])
    w, hh = a["_weight"], a["_household"]
    out = {}
    for name in (*DOLLARS, *COUNTS):
        diff = b[name] - a[name]
        out[name] = {
            "label": DOLLARS.get(name) or COUNTS[name],
            "unit": "dollars" if name in DOLLARS else "persons",
            "a_total": float(np.sum(a[name] * w)),
            "b_total": float(np.sum(b[name] * w)),
            "b_minus_a": float(np.sum(diff * w)),
            "b_minus_a_se": bootstrap_se(lambda d, w, m: np.sum(d * w * m), hh, reps, 4, diff, w),
            "households_differing": int(np.sum(np.abs(diff) > 1e-6)),
        }
    return out


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def fmt_total(value: float, unit: str) -> str:
    if unit == "dollars":
        return f"${value / 1e9:,.2f}B"
    return f"{value / 1e6:,.2f}M"


def markdown(result: dict) -> str:
    s, t, info = result["spm_unit"], result["tax_unit"], result["sample"]
    lines = [
        f"# H.R. 1428 household line: Microcosm sample, {result['year']}",
        "",
        f"Generated by `scripts/hr1428_sample_run.py` on {result['generated_utc']} "
        f"(commit {result['provenance']['git_commit'][:7]}, policyengine-us "
        f"{result['provenance']['policyengine_us']}). Every figure is a weighted aggregate "
        "over a sample; none comes from Fiscal Lab.",
        "",
        "## Sample",
        "",
        f"- {info['draws']:,} systematic PPS draws from the Microcosm US {info['release_time_period']} "
        f"release ({info['households']:,} distinct households, {info['persons']:,} persons; "
        f"{info['households_hit_more_than_once']} households drawn twice or more).",
        f"- Kish effective sample size: {info['kish_effective_n_sample']:,.0f} "
        f"(the full file's is {info['kish_effective_n_population']:,.0f}).",
        "- Standard errors resample households with replacement, "
        f"{result['bootstrap_reps']} replicates: an approximation for a systematic sample.",
        "",
        "## The line against today's guideline",
        "",
        "| Measure | SPM units | Tax units |",
        "|---|---|---|",
    ]
    for key, label in (
        ("mean_ratio_unit_weighted", "Mean ratio, unit-weighted"),
        ("mean_ratio_person_weighted", "Mean ratio, person-weighted"),
        ("ratio_of_totals", "Ratio of weighted totals"),
    ):
        lines.append(
            f"| {label} | {s[key]:.3f} (SE {s[key + '_se']:.3f}) | {t[key]:.3f} (SE {t[key + '_se']:.3f}) |"
        )
    lines.append(
        f"| Share at the floor (today's guideline) | {s['share_at_floor_unit_weighted']:.1%} "
        f"| {t['share_at_floor_unit_weighted']:.1%} |"
    )
    for p in ("p10", "p25", "p50", "p75", "p90"):
        lines.append(
            f"| Ratio, {p} | {s['percentiles_unit_weighted'][p]:.2f} | {t['percentiles_unit_weighted'][p]:.2f} |"
        )
    lines += [
        "",
        f"Fiscal Lab reports a national average of about {FLAT_FACTOR} and a range of 1.54-2.54.",
        "",
        "### Components, SPM units (mean dollars per unit, unit-weighted)",
        "",
        "| Component | Mean |",
        "|---|---|",
    ]
    for c, v in s["components_mean_dollars_unit_weighted"].items():
        lines.append(f"| {c} | ${v:,.0f} |")
    lines += [
        f"| Sum before the floor | ${sum(s['components_mean_dollars_unit_weighted'].values()):,.0f} |",
        f"| Line after the floor | ${s['line_mean_dollars_unit_weighted']:,.0f} |",
        f"| Today's guideline | ${s['guideline_mean_dollars_unit_weighted']:,.0f} |",
        "",
        "### By SPM unit size",
        "",
        "| Size | Units in sample | Mean ratio |",
        "|---|---|---|",
    ]
    for size, v in s["by_size"].items():
        lines.append(f"| {size} | {v['units']:,} | {v['mean_ratio_unit_weighted']:.2f} |")
    sp = s["state_spread"]
    lines += [
        "",
        "## By State (SPM units, person-weighted)",
        "",
        f"Across the {sp['states_shown']} States with at least {result['min_cell']} sample households, "
        f"the mean ratio runs from {sp['min']:.2f} ({sp['min_state']}) to {sp['max']:.2f} "
        f"({sp['max_state']}); the population-weighted 10th-90th percentile range is "
        f"{sp['p10_across_states_person_weighted']:.2f}-{sp['p90_across_states_person_weighted']:.2f}. "
        f"The other {sp['states_pooled']} States ({sp['pooled_sample_households']} sample households) "
        f"are pooled: {sp['pooled_mean_ratio_person_weighted']:.2f}.",
        "",
        "| State | Sample households | Mean ratio |",
        "|---|---|---|",
    ]
    for state, v in s["by_state"].items():
        ratio = "pooled" if v["mean_ratio_person_weighted"] is None else f"{v['mean_ratio_person_weighted']:.2f}"
        lines.append(f"| {state} | {v['sample_households']} | {ratio} |")
    if "reach" in result:
        lines += [
            "",
            "## Reach check",
            "",
            f"A = the structural reform in flat mode (each overridden line = {FLAT_FACTOR} x today's "
            f"guideline); B = the parametric `hr1428_poverty_line` (the guideline parameter x {FLAT_FACTOR}). "
            "B moves every guideline reader; A moves only the overridden variables and their readers. "
            "B - A is what the unpatched readers carry. H = the household line. Medicaid and CHIP "
            "appear only as eligible-person counts. All are sample estimates of national totals.",
            "",
            "| Program | Baseline | A: flat structural | B: parametric | B - A (SE) | Households differing | H: household line |",
            "|---|---|---|---|---|---|---|",
        ]
        for name, v in result["reach"]["flat_vs_parametric"].items():
            h = result["reach"]["household_line_totals"][name]
            base = result["reach"]["baseline_totals"][name]
            lines.append(
                f"| {v['label']} | {fmt_total(base, v['unit'])} | {fmt_total(v['a_total'], v['unit'])} | {fmt_total(v['b_total'], v['unit'])} "
                f"| {fmt_total(v['b_minus_a'], v['unit'])} ({fmt_total(v['b_minus_a_se'], v['unit'])}) "
                f"| {v['households_differing']} | {fmt_total(h, v['unit'])} |"
            )
    lines += [
        "",
        "## Run",
        "",
        f"- Release sha256 `{result['provenance']['release_sha256']}`.",
        f"- Wall time {result['run']['seconds']:,.0f} s; peak resident memory {result['run']['peak_rss_gb']:.1f} GB.",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--release", type=Path, default=DEFAULT_RELEASE)
    parser.add_argument("--households", type=int, default=3000)
    parser.add_argument("--year", type=int, default=2031)
    parser.add_argument("--seed", type=int, default=20261201)
    parser.add_argument("--min-cell", type=int, default=10)
    parser.add_argument("--bootstrap", type=int, default=500)
    parser.add_argument("--reach", action="store_true")
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "hr1428_sample")
    args = parser.parse_args()
    if args.households > 3000:
        parser.error("the brief caps the sample at 3,000 households")

    started = time.time()
    log(f"sampling {args.households} households from {args.release.name}")
    dataset, info = sample_dataset(args.release, args.households, args.seed)
    log(f"sample: {info}")

    sim = microsim(dataset, hr1428_household_line_reform())
    result = {"year": args.year, "sample": info, "min_cell": args.min_cell, "bootstrap_reps": args.bootstrap}
    for unit in ("spm_unit", "tax_unit"):
        frame = unit_frame(sim, args.year, unit)
        result[unit] = summarize_line(frame, unit, args.min_cell, args.bootstrap)
        log(f"{unit}: mean ratio {result[unit]['mean_ratio_unit_weighted']:.3f}")
        del frame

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
        result["reach"] = {
            "flat_vs_parametric": compare_totals(flat, parametric, args.bootstrap),
            "household_line_totals": {
                name: float(np.sum(household_line[name] * household_line["_weight"]))
                for name in (*DOLLARS, *COUNTS)
            },
            "baseline_totals": {
                name: float(np.sum(baseline[name] * baseline["_weight"]))
                for name in (*DOLLARS, *COUNTS)
            },
        }
    del sim
    gc.collect()

    result["generated_utc"] = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime())
    result["provenance"] = {
        "release": str(args.release.name),
        "release_sha256": sha256(args.release),
        "git_commit": subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
        ).stdout.strip(),
        "policyengine_us": metadata.version("policyengine-us"),
    }
    result["run"] = {
        "seconds": time.time() - started,
        "peak_rss_gb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    stem = f"{args.out}_{args.year}"
    Path(f"{stem}.json").write_text(json.dumps(result, indent=2) + "\n")
    Path(f"{stem}.md").write_text(markdown(result))
    log(f"wrote {stem}.json and {stem}.md")


if __name__ == "__main__":
    main()
