"""H.R. 1428 component (I): food, clothing, telephone and internet by CU size.

Builds the 83 percent of the 47th-53rd percentile band mean of annual
food + clothing + telephone + internet ("FCTI") spending per consumer unit
(CU) size 1-8, from the BLS Consumer Expenditure Survey (CE) Interview
public-use microdata, collection quarters 2021Q1-2025Q4, in 2025 dollars.

Inputs (BLS public domain; cite the Bureau of Labor Statistics):
  intrvw20.zip ... intrvw25.zip   CE PUMD Interview CSV packages
Output: one row per size with aggregate statistics only.

Usage:
  python -I ce_fcti.py --raw-dir RAW --extract-dir EXTRACT --out OUT.csv

Method notes (see docs/hr1428_sources/ce.md):
  * food: FOODCQ + FOODPQ where FMLI carries them (fmli211-fmli241).
    From fmli242 BLS dropped FOODCQ; food = FDAWAYCQ + FDAWAYPQ +
    GROCERCQ + GROCERPQ - (1 - 0.80) * MTBI UCC 790210, i.e. BLS's 2023
    errata rule (80 percent of "all grocery purchases, including nonfood"
    counted as food) carried forward. The carry-forward is our inference.
  * clothing: APPARCQ + APPARPQ.
  * telephone: TELEPHCQ + TELEPHPQ (UCCs 270102, 270104, 270106).
  * internet: MTBI COST for UCCs 690114 and 690116 summed by NEWID.
  * 3-month reference-period total x 4 = annual; CPI-U annual average of
    the interview year (QINTRVYR) -> 2025 dollars.
  * size cells FAM_SIZE 1..7, 8 = 8 or more; weights FINLWT21; band =
    records whose weighted midpoint percentile rank lies in [47, 53].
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

# (package year, file label) for the 20 collection quarters 2021Q1-2025Q4.
QUARTERS = [
    ("20", "211"),
    ("21", "212"),
    ("21", "213"),
    ("21", "214"),
    ("21", "221"),
    ("22", "222"),
    ("22", "223"),
    ("22", "224"),
    ("22", "231"),
    ("23", "232"),
    ("23", "233"),
    ("23", "234"),
    ("23", "241"),
    ("24", "242"),
    ("24", "243"),
    ("24", "244"),
    ("24", "251"),
    ("25", "252"),
    ("25", "253"),
    ("25", "254"),
]
# Re-released first quarters ("x" files) in the following package; used only
# for a sensitivity run.
X_ALTERNATES = {"241": ("24", "241x"), "251": ("25", "251x")}

INTERNET_UCCS = {
    "690114": "Computer information services (internet)",
    "690116": "Internet services away from home",
}
GROCERY_UCC = "790210"  # all grocery store purchases, including nonfood
OOT_FOOD_UCC = "190904"  # food prepared by CU on out-of-town trips
FOOD_GROCERY_SHARE = 0.80  # BLS 2023 errata allocation of 790210 to food
BAND_LO, BAND_HI = 47.0, 53.0
SHARE = 0.83
PRICE_YEAR = 2025
YEARS = list(range(2021, 2026))
MAX_SIZE = 8

FMLI_COLS = [
    "NEWID",
    "FAM_SIZE",
    "FINLWT21",
    "QINTRVYR",
    "QINTRVMO",
    "FOODCQ",
    "FOODPQ",
    "FDAWAYCQ",
    "FDAWAYPQ",
    "GROCERCQ",
    "GROCERPQ",
    "APPARCQ",
    "APPARPQ",
    "TELEPHCQ",
    "TELEPHPQ",
]


# sha256 of each intrvw{pk}.zip as logged at download (docs/hr1428_sources/ce.md).
EXPECTED_SHA256 = {
    "20": "de226eaf9b18eb4721e8aca385c94101b8061a74decc5b9f52667c29cf01ba8a",
    "21": "9b449829fd10ee71227a3de044e6b6d67e568cc7c02a759dda14e4b0278697f0",
    "22": "c99a2f47c0084b7a88812b34c56a1a288be2798ff010b2b59dcf87e072773e17",
    "23": "97e9a17edeee28e77a3fd5a7d874e5f4b9034222be204e25b0d902f4c82235ac",
    "24": "421ec90c2b8469c10f91eac27988f65f5d09fcfa9944e5069bb00b5460677f26",
    "25": "d68d09c237cd14a1c6992f902f972662b40d283e63877e90932a17f5674c2038",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def crc32(path: Path) -> int:
    c = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            c = zlib.crc32(chunk, c)
    return c & 0xFFFFFFFF


def extract_member(raw_dir: Path, extract_dir: Path, pk: str, name: str) -> Path:
    """Extract one known CSV from intrvw{pk}.zip into extract_dir/intrvw{pk}/."""
    zpath = raw_dir / f"intrvw{pk}.zip"
    member = f"intrvw{pk}/{name}"
    dest_dir = extract_dir / f"intrvw{pk}"
    dest = dest_dir / name
    with zipfile.ZipFile(zpath) as z:
        info = z.getinfo(member)
        if dest.exists() and dest.stat().st_size == info.file_size and crc32(dest) == info.CRC:
            return dest
        dest_dir.mkdir(parents=True, exist_ok=True)
        with z.open(info) as src, open(dest, "wb") as out:
            while True:
                buf = src.read(1 << 20)
                if not buf:
                    break
                out.write(buf)
    return dest


def cpi_u_annual() -> tuple[dict[int, float], dict[int, int]]:
    """Annual averages of the monthly values present in policyengine_us."""
    from policyengine_us import CountryTaxBenefitSystem

    param = CountryTaxBenefitSystem().parameters.gov.bls.cpi.cpi_u
    monthly: dict[int, list[float]] = {}
    for v in param.values_list:
        y = int(v.instant_str[:4])
        monthly.setdefault(y, []).append(float(v.value))
    need = YEARS + [PRICE_YEAR]
    avg = {y: float(np.mean(monthly[y])) for y in need}
    n = {y: len(monthly[y]) for y in need}
    return avg, n


def load_quarter(raw_dir: Path, extract_dir: Path, pk: str, label: str) -> pd.DataFrame:
    fmli_path = extract_member(raw_dir, extract_dir, pk, f"fmli{label}.csv")
    mtbi_path = extract_member(raw_dir, extract_dir, pk, f"mtbi{label}.csv")
    hdr = pd.read_csv(fmli_path, nrows=0).columns
    f = pd.read_csv(fmli_path, usecols=[c for c in FMLI_COLS if c in hdr])
    f = f.set_index("NEWID")

    def col(c: str) -> pd.Series:
        return pd.to_numeric(f[c], errors="coerce").fillna(0.0)

    ucc_keep = list(INTERNET_UCCS) + [GROCERY_UCC, OOT_FOOD_UCC]
    m = pd.read_csv(
        mtbi_path,
        usecols=["NEWID", "UCC", "COST"],
        dtype={"UCC": str},
    )
    m = m[m["UCC"].isin(ucc_keep)]
    by = (
        m.groupby(["NEWID", "UCC"])["COST"]
        .sum()
        .unstack(fill_value=0.0)
        .reindex(columns=ucc_keep, fill_value=0.0)
        .reindex(f.index, fill_value=0.0)
    )

    out = pd.DataFrame(index=f.index)
    out["quarter"] = label
    out["year"] = pd.to_numeric(f["QINTRVYR"], errors="coerce")
    out["size_raw"] = pd.to_numeric(f["FAM_SIZE"], errors="coerce")
    out["weight"] = pd.to_numeric(f["FINLWT21"], errors="coerce")
    out["food_away"] = col("FDAWAYCQ") + col("FDAWAYPQ")
    out["grocery_790210"] = by[GROCERY_UCC]
    out["oot_190904"] = by[OOT_FOOD_UCC]
    if "FOODCQ" in f.columns:
        out["food_bls"] = col("FOODCQ") + col("FOODPQ")
        out["food_source"] = "FOODCQ+FOODPQ"
    else:
        out["food_bls"] = np.nan
        out["food_source"] = "FDAWAY+GROCER-0.2*790210"
    if "GROCERCQ" in f.columns:
        out["grocer"] = col("GROCERCQ") + col("GROCERPQ")
    else:
        out["grocer"] = np.nan
    out["apparel"] = col("APPARCQ") + col("APPARPQ")
    out["telephone"] = col("TELEPHCQ") + col("TELEPHPQ")
    out["internet_690114"] = by["690114"]
    out["internet_690116"] = by["690116"]
    return out.reset_index(drop=True)


def food_primary(d: pd.DataFrame) -> pd.Series:
    """FOODCQ+FOODPQ where present; else FDAWAY + 190904 + 0.80 * 790210."""
    imputed = d["food_away"] + d["oot_190904"] + FOOD_GROCERY_SHARE * d["grocery_790210"]
    return d["food_bls"].where(d["food_bls"].notna(), imputed)


def midpoint_ranks(v: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Weighted midpoint percentile rank (0-100); tied values share a rank."""
    order = np.argsort(v, kind="mergesort")
    vs, ws = v[order], w[order]
    _, start, counts = np.unique(vs, return_index=True, return_counts=True)
    gw = np.add.reduceat(ws, start)
    cum = np.cumsum(gw)
    mid = 100.0 * (cum - gw / 2.0) / cum[-1]
    ranks_sorted = np.repeat(mid, counts)
    ranks = np.empty_like(ranks_sorted)
    ranks[order] = ranks_sorted
    return ranks


def band_stats(v: np.ndarray, w: np.ndarray) -> tuple[float, int, np.ndarray]:
    r = midpoint_ranks(v, w)
    inb = (r >= BAND_LO) & (r <= BAND_HI)
    if not inb.any():
        return float("nan"), 0, inb
    return float(np.sum(v[inb] * w[inb]) / np.sum(w[inb])), int(inb.sum()), inb


def build(d: pd.DataFrame, cpi: dict[int, float], fcti_col: str) -> pd.DataFrame:
    rows = []
    for size in range(1, MAX_SIZE + 1):
        s = d[d["size"] == size]
        v = s[fcti_col].to_numpy(float)
        w = s["weight"].to_numpy(float)
        bm, nb, _ = band_stats(v, w)
        per_year, per_year_n = [], []
        for y in YEARS:
            sy = s[s["year"] == y]
            pb, pn, _ = band_stats(sy[fcti_col].to_numpy(float), sy["weight"].to_numpy(float))
            per_year.append(pb)
            per_year_n.append(pn)
        rows.append(
            {
                "size": size,
                "annual_fcti_83pct": SHARE * bm,
                "band_mean": bm,
                "per_year_avg_83pct": SHARE * float(np.mean(per_year)),
                "weighted_mean_fcti": float(np.sum(v * w) / np.sum(w)),
                "records": int(len(s)),
                "band_records": nb,
                "price_year": PRICE_YEAR,
                **{f"band_mean_{y}": pb for y, pb in zip(YEARS, per_year)},
                **{f"band_n_{y}": pn for y, pn in zip(YEARS, per_year_n)},
            }
        )
    return pd.DataFrame(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw-dir", required=True, type=Path)
    ap.add_argument("--extract-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args()
    raw_dir, extract_dir = args.raw_dir.resolve(), args.extract_dir.resolve()
    if raw_dir not in extract_dir.parents:
        sys.exit("--extract-dir must sit under --raw-dir")

    print("sha256 of inputs:")
    for pk in sorted({pk for pk, _ in QUARTERS} | {pk for pk, _ in X_ALTERNATES.values()}):
        p = raw_dir / f"intrvw{pk}.zip"
        digest = sha256(p)
        print(f"  {p.name} {p.stat().st_size} {digest}")
        if digest != EXPECTED_SHA256[pk]:
            sys.exit(f"{p.name} sha256 differs from the logged download")

    cpi, n_months = cpi_u_annual()
    print("CPI-U annual averages (policyengine_us gov.bls.cpi.cpi_u):")
    for y in sorted(cpi):
        print(f"  {y}: {cpi[y]:.3f} from {n_months[y]} months")

    frames = [load_quarter(raw_dir, extract_dir, pk, q) for pk, q in QUARTERS]
    d = pd.concat(frames, ignore_index=True)
    alt = {q: load_quarter(raw_dir, extract_dir, pk, xq) for q, (pk, xq) in X_ALTERNATES.items()}

    def prepare(df: pd.DataFrame) -> pd.DataFrame:
        n0 = len(df)
        df = df[df["size_raw"].notna() & (df["size_raw"] >= 1) & df["weight"].notna() & (df["weight"] > 0)].copy()
        df = df[df["year"].isin(YEARS)].copy()
        if len(df) != n0:
            print(f"  dropped {n0 - len(df)} records (missing size/weight or out-of-range year)")
        df["size"] = df["size_raw"].clip(upper=MAX_SIZE).astype(int)
        factor = df["year"].map(lambda y: cpi[PRICE_YEAR] / cpi[int(y)])
        df["food"] = food_primary(df)
        df["internet"] = df["internet_690114"] + df["internet_690116"]
        for c in ["food", "apparel", "telephone", "internet", "food_away", "grocery_790210", "oot_190904", "internet_690116"]:
            df[c + "_r"] = 4.0 * df[c] * factor
        df["fcti"] = df["food_r"] + df["apparel_r"] + df["telephone_r"] + df["internet_r"]
        return df

    print("Primary run:")
    d = prepare(d)
    res = build(d, cpi, "fcti")
    out_cols = [
        "size",
        "annual_fcti_83pct",
        "band_mean",
        "per_year_avg_83pct",
        "weighted_mean_fcti",
        "records",
        "band_records",
        "price_year",
    ]
    csv = res[out_cols].copy()
    for c in ["annual_fcti_83pct", "band_mean", "per_year_avg_83pct", "weighted_mean_fcti"]:
        csv[c] = csv[c].round(2)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    csv.to_csv(args.out, index=False, float_format="%.2f")
    print(f"wrote {args.out}")
    pd.set_option("display.width", 220)
    print(csv.to_string(index=False))

    # ---- diagnostics (aggregates only) ----
    print("\nPer-year band means (2025 dollars) by size:")
    print(res[["size"] + [f"band_mean_{y}" for y in YEARS]].round(0).to_string(index=False))
    print("Per-year band record counts by size:")
    print(res[["size"] + [f"band_n_{y}" for y in YEARS]].to_string(index=False))
    print("Records with FCTI <= 0 by size:", d[d["fcti"] <= 0].groupby("size").size().to_dict())
    print("Weighted share of records in the pooled band by size:")
    for size in range(1, MAX_SIZE + 1):
        s = d[d["size"] == size]
        _, _, inb = band_stats(s["fcti"].to_numpy(float), s["weight"].to_numpy(float))
        print(f"  size {size}: {s['weight'][inb].sum() / s['weight'].sum():.4f}")
    print("\nRecords by size and interview year:")
    print(pd.crosstab(d["size"], d["year"]).to_string())
    mono = bool(np.all(np.diff(res["annual_fcti_83pct"].to_numpy()) > 0))
    print(f"\nannual_fcti_83pct rises with size: {mono}")

    print("\nWeighted mean annual components (2025 dollars), all CUs, by interview year:")
    comp = ["food_r", "apparel_r", "telephone_r", "internet_r", "fcti"]
    wm = d.groupby("year").apply(lambda g: pd.Series({c: np.average(g[c], weights=g["weight"]) for c in comp}), include_groups=False)
    print(wm.round(0).to_string())

    print("\nPooled band composition (weighted means within each size's 47-53 band, 2025 dollars):")
    rows = []
    for size in range(1, MAX_SIZE + 1):
        s = d[d["size"] == size]
        _, _, inb = band_stats(s["fcti"].to_numpy(float), s["weight"].to_numpy(float))
        b = s[inb]
        rows.append({"size": size, **{c: np.average(b[c], weights=b["weight"]) for c in comp}})
    print(pd.DataFrame(rows).round(0).to_string(index=False))

    print("\nWeighted mean annual internet 690116 (away from home), all CUs:", round(np.average(d["internet_690116_r"], weights=d["weight"]), 2))
    print("Food-source counts:", d.groupby("food_source").size().to_dict())

    # ---- sensitivities: 83% values by size ----
    sens = {"primary": res.set_index("size")["annual_fcti_83pct"]}

    def rerun(df: pd.DataFrame, name: str) -> None:
        sens[name] = build(df, cpi, "fcti").set_index("size")["annual_fcti_83pct"]

    # S1: food = all grocery purchases (no 80% allocation) from fmli242 on.
    s1 = d.copy()
    factor = s1["year"].map(lambda y: cpi[PRICE_YEAR] / cpi[int(y)])
    no_alloc = s1["food_away"] + s1["oot_190904"] + s1["grocery_790210"]
    s1["food_r"] = 4.0 * s1["food_bls"].where(s1["food_bls"].notna(), no_alloc) * factor
    s1["fcti"] = s1["food_r"] + s1["apparel_r"] + s1["telephone_r"] + s1["internet_r"]
    rerun(s1, "S1_grocery_100pct_from_2024Q2")

    # S2: home internet only (drop 690116).
    s2 = d.copy()
    s2["fcti"] = s2["fcti"] - s2["internet_690116_r"]
    rerun(s2, "S2_internet_690114_only")

    # S3: x files for 2024Q1 and 2025Q1.
    s3 = pd.concat([f for (pk, q), f in zip(QUARTERS, frames) if q not in X_ALTERNATES] + list(alt.values()), ignore_index=True)
    s3 = prepare(s3)
    rerun(s3, "S3_x_files_241x_251x")

    # S4: food share of grocery purchases = pre-2023Q2 observed ratio, applied from 2023Q2.
    pre_frames = pd.concat([f for (pk, q), f in zip(QUARTERS, frames) if q in ["211", "212", "213", "214", "221", "222", "223", "224", "231"]])
    pre_frames = pre_frames[pre_frames["weight"] > 0]
    # food at home BLS = food_bls - food_away; share = sum(w*(fdhome-190904)) / sum(w*790210)
    fdhome_grocery = pre_frames["food_bls"] - pre_frames["food_away"] - pre_frames["oot_190904"]
    share = float(np.sum(pre_frames["weight"] * fdhome_grocery) / np.sum(pre_frames["weight"] * pre_frames["grocery_790210"]))
    print(f"\nObserved weighted food share of grocery purchases (790240/790210), fmli211-fmli231: {share:.4f}")
    s4 = d.copy()
    late = ~s4["quarter"].isin(["211", "212", "213", "214", "221", "222", "223", "224", "231"])
    food4 = s4["food_away"] + s4["oot_190904"] + share * s4["grocery_790210"]
    s4.loc[late, "food_r"] = 4.0 * food4[late] * factor[late]
    s4["fcti"] = s4["food_r"] + s4["apparel_r"] + s4["telephone_r"] + s4["internet_r"]
    rerun(s4, "S4_observed_food_share_from_2023Q2")

    print("\nSensitivities: annual_fcti_83pct by size (2025 dollars):")
    print(pd.DataFrame(sens).round(0).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
