"""Repair the confirmed B3 spread-scaling defect in a feature table."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

FEATURE_COLUMNS = [
    "midprice_returns",
    "spread_normalized",
    "order_book_imbalance",
    "trade_intensity",
]
NON_SPREAD_COLUMNS = [c for c in FEATURE_COLUMNS if c != "spread_normalized"]


def repair(reference_path: str, current_path: str, output_path: str) -> None:
    output = Path(output_path)
    if output.exists() and any(output.samefile(path) for path in (reference_path, current_path)):
        raise SystemExit("Refusing repair: output would overwrite an input dataset")
    reference = pd.read_csv(reference_path)
    current = pd.read_csv(current_path)
    if len(reference) != len(current):
        raise SystemExit("Reference and current row counts must match")
    missing = [c for c in FEATURE_COLUMNS if c not in reference or c not in current]
    if missing:
        raise SystemExit(f"Missing required feature columns: {missing}")
    for column in NON_SPREAD_COLUMNS:
        if not np.allclose(reference[column], current[column], rtol=0, atol=0):
            raise SystemExit(f"Refusing repair: {column} does not match reference")

    ref_spread = reference["spread_normalized"].to_numpy()
    cur_spread = current["spread_normalized"].to_numpy()
    nonzero = ref_spread != 0
    if np.any(cur_spread[~nonzero] != 0):
        raise SystemExit("Refusing repair: current spread is nonzero where reference is zero")
    ratios = cur_spread[nonzero] / ref_spread[nonzero]
    if not nonzero.any() or not np.allclose(ratios, 4.0, rtol=0, atol=1e-11):
        raise SystemExit("Refusing repair: current spread is not exactly 4x reference")

    repaired = current.copy()
    repaired["spread_normalized"] = repaired["spread_normalized"] / 4.0
    output.parent.mkdir(parents=True, exist_ok=True)
    repaired.to_csv(output, index=False)
    print(f"[repair_b3] repaired spread_normalized in {len(repaired)} rows")
    print(f"[repair_b3] wrote {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Repair the confirmed B3 spread scaling defect")
    parser.add_argument("--reference", required=True)
    parser.add_argument("--current", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    repair(args.reference, args.current, args.output)
