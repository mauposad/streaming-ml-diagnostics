"""
scripts/make_b1_seed.py  [B1]

Build a fixed "already running for a while" features.parquet used as the
initial condition for B1 before/after runs. Rows come from the supplied
reference features (data/challenges/b3_reference_features.csv), repeated with
timestamps shifted forward each cycle so they stay unique and increasing
(same idea as the b1_long_ticks workload). Deterministic: same --rows -> same file.

Usage:
    python scripts/make_b1_seed.py --rows 800000
    -> data/b1_seed/features_seed_800000.parquet
"""
import argparse
import os

import pandas as pd

SRC = "data/challenges/b3_reference_features.csv"


def make_seed(rows):
    ref = pd.read_csv(SRC)
    ts = pd.to_datetime(ref["timestamp"])
    span = (ts.max() - ts.min()) + pd.Timedelta(seconds=1)
    reps = rows // len(ref) + 1
    parts = []
    for k in range(reps):
        d = ref.copy()
        d["timestamp"] = (ts + span * k).dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        parts.append(d)
    return pd.concat(parts, ignore_index=True).iloc[:rows]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, required=True)
    ap.add_argument("--out_dir", default="data/b1_seed")
    a = ap.parse_args()
    os.makedirs(a.out_dir, exist_ok=True)
    out = os.path.join(a.out_dir, f"features_seed_{a.rows}.parquet")
    make_seed(a.rows).to_parquet(out, engine="pyarrow", index=False)
    print(f"[make_b1_seed] wrote {a.rows} rows -> {out} ({os.path.getsize(out)//1024} KB)")
