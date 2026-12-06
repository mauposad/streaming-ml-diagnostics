"""
scripts/verify_b1_layout.py  [B1]

Check a REAL append-mode output directory (default data/processed, as left by
`scripts/run_b1_trial.sh <label> append ...`) on a temporary copy:
  - every row is readable: base file + part files, row count adds up
  - training's loader (models/train_baseline.load_training_data) and the
    monitoring loader (monitoring/drift_report.load_table) return the same rows
  - a logistic-regression fit exactly like train_baseline.main() runs on it
  - compaction folds the parts into one file with identical values
Writes a short record to evidence/b1/layout_check.txt. The original directory
is not modified. (Synthetic rewrite-vs-append equality is covered by
tests/test_b1_feature_store.py.)

Usage:
    python scripts/verify_b1_layout.py [--dir data/processed]
"""
import argparse
import os
import shutil
import sys
import tempfile
import time

import pandas as pd

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
for sub in ("", "models", "monitoring", "scripts"):
    sys.path.insert(0, os.path.join(ROOT, sub))

from features.feature_store import load_features_from, part_files  # noqa: E402

FEATURES = ["midprice_returns", "spread_normalized", "order_book_imbalance", "trade_intensity"]


def main(src, out):
    import compact_features
    import drift_report
    import train_baseline
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    lines = [f"# B1 append-layout check on real data ({time.strftime('%Y-%m-%d %H:%M')})", f"source: {src}"]
    tmp = tempfile.mkdtemp()
    d = os.path.join(tmp, "processed")
    shutil.copytree(src, d, ignore=shutil.ignore_patterns("features_parts_compacted"))

    parts = part_files(os.path.join(d, "features_parts"))
    base_rows = len(pd.read_parquet(os.path.join(d, "features.parquet")))
    part_rows = sum(len(pd.read_parquet(p)) for p in parts)
    allrows = load_features_from(d)
    lines.append(f"base rows {base_rows:,} + {len(parts)} part files ({part_rows:,} rows) "
                 f"-> loaded {len(allrows):,} rows")
    assert len(allrows) == base_rows + part_rows and len(parts) > 0

    train_df = train_baseline.load_training_data(d)
    mon_df = drift_report.prepare(drift_report.load_table(d), "current")
    pd.testing.assert_frame_equal(train_df.reset_index(drop=True), allrows.dropna(subset=FEATURES).reset_index(drop=True))
    pd.testing.assert_frame_equal(mon_df[FEATURES].reset_index(drop=True), train_df[FEATURES].reset_index(drop=True))
    lines.append(f"training loader rows {len(train_df):,}; monitoring loader rows {len(mon_df):,}: identical")

    df = train_df.copy()
    df["label"], tau = train_baseline.label_spikes(df)
    df = df.dropna(subset=["label"])
    tr, _, _ = train_baseline.time_split(df)
    model = LogisticRegression(max_iter=500, class_weight="balanced")
    model.fit(StandardScaler().fit_transform(tr[FEATURES]), tr["label"])
    lines.append(f"logistic regression fitted on {len(tr):,} training rows (as in train_baseline.main)")

    before = allrows
    summary = compact_features.compact(d)
    after = load_features_from(d)
    pd.testing.assert_frame_equal(after, before)
    lines.append(f"compaction: {summary['parts_compacted']} parts -> 1 file of {summary['rows_after']:,} rows; "
                 f"values identical; parts left in features_parts/: {len(part_files(os.path.join(d, 'features_parts')))}")
    shutil.rmtree(tmp)
    lines.append("RESULT: PASS")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    open(out, "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"[verify_b1_layout] wrote {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="data/processed")
    ap.add_argument("--out", default="evidence/b1/layout_check.txt")
    a = ap.parse_args()
    main(a.dir, a.out)
