"""
tests/test_b1_feature_store.py  [B1]

Checks that the append-only layout is a storage change only:
  1. The same feature rows saved with rewrite mode and with append mode read
     back frame-equal (values, dtypes, order), including a final partial batch.
  2. Training (models/train_baseline.py) and monitoring (monitoring/drift_report.py)
     read the append layout and get exactly the same data; a model fitted on
     either layout has identical coefficients.
  3. Compaction folds the parts into one file without changing any value,
     archives the parts, and leaves later parts for the next run.

Feature rows are produced by the featurizer's own pure functions from the
supplied B1 workload, so they match what the live featurizer writes.
No Kafka, Docker or MLflow server is needed.

Run:  python -m pytest tests/test_b1_feature_store.py -q
"""
import os
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "models"))
sys.path.insert(0, os.path.join(ROOT, "monitoring"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from features import featurizer as fz  # noqa: E402
from features.feature_store import load_features_from, part_files  # noqa: E402

FEATURES = ["midprice_returns", "spread_normalized", "order_book_imbalance", "trade_intensity"]
WORKLOAD = os.path.join(ROOT, "data", "challenges", "b1_long_ticks.jsonl")


def feature_rows(n_raw=2000):
    """Same parse -> compute -> trade_intensity path as the live featurizer."""
    rows, prev, window = [], None, fz.TradeIntensityWindow()
    with open(WORKLOAD) as f:
        for i, line in enumerate(f):
            if i >= n_raw:
                break
            tick = fz.parse_ticker_message(line)
            if tick is None or not tick.get("timestamp"):
                continue
            feats = fz.compute_features(tick, prev)
            feats["trade_intensity"] = window.update(fz.parse_timestamp(tick["timestamp"]))
            prev = feats["midprice"]
            rows.append(feats)
    return rows


def write_both_layouts(tmp_path, rows, seed_n=300, flush_every=25):
    """Seed both dirs identically, then persist the remaining rows batch by batch
    with the featurizer's own rewrite (_append_parquet) and append (_write_part)."""
    dirs = {}
    for mode in ("rewrite", "append"):
        d = tmp_path / mode
        (d / "features_parts").mkdir(parents=True)
        pd.DataFrame(rows[:seed_n]).to_parquet(d / "features.parquet", index=False)
        rest = rows[seed_n:]
        for b, start in enumerate(range(0, len(rest), flush_every)):
            batch = rest[start:start + flush_every]
            if mode == "rewrite":
                fz._append_parquet(batch, str(d / "features.parquet"))
            else:
                fz._write_part(batch, str(d / "features_parts"), run_id=1700000000, batch_idx=b)
        dirs[mode] = str(d)
    return dirs


@pytest.fixture(scope="module")
def rows():
    r = feature_rows()
    assert len(r) > 1000 and (len(r) - 300) % 25 != 0, "want a final partial batch"
    return r


def test_layouts_are_frame_equal(tmp_path, rows):
    dirs = write_both_layouts(tmp_path, rows)
    expected = pd.DataFrame(rows)
    rewrite = load_features_from(dirs["rewrite"])
    append = load_features_from(dirs["append"])
    assert len(part_files(os.path.join(dirs["append"], "features_parts"))) > 0
    pd.testing.assert_frame_equal(rewrite, expected)
    pd.testing.assert_frame_equal(append, expected)


def test_training_and_monitoring_read_append_layout(tmp_path, rows):
    import drift_report
    import train_baseline
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    dirs = write_both_layouts(tmp_path, rows)

    # training loader (same function main() uses)
    tr_rewrite = train_baseline.load_training_data(dirs["rewrite"])
    tr_append = train_baseline.load_training_data(dirs["append"])
    pd.testing.assert_frame_equal(tr_rewrite, tr_append)

    # same labels, split and model fit as main() -> identical coefficients
    coefs = []
    for df in (tr_rewrite, tr_append):
        df = df.copy()
        df["label"], _ = train_baseline.label_spikes(df)
        df = df.dropna(subset=["label"])
        train_df, _, _ = train_baseline.time_split(df)
        scaler = StandardScaler().fit(train_df[FEATURES])
        model = LogisticRegression(max_iter=500, class_weight="balanced")
        model.fit(scaler.transform(train_df[FEATURES]), train_df["label"])
        coefs.append(np.r_[model.coef_.ravel(), model.intercept_])
    np.testing.assert_array_equal(coefs[0], coefs[1])

    # monitoring loader accepts the directory and sees every row
    mon = drift_report.prepare(drift_report.load_table(dirs["append"]), "current")
    assert len(mon) == len(rows)
    pd.testing.assert_frame_equal(mon[FEATURES], pd.DataFrame(rows)[FEATURES])


def test_compaction_preserves_rows_and_keeps_late_parts(tmp_path, rows):
    import compact_features

    dirs = write_both_layouts(tmp_path, rows)
    d = dirs["append"]
    before = load_features_from(d)
    n_parts = len(part_files(os.path.join(d, "features_parts")))

    summary = compact_features.compact(d)
    assert summary["parts_compacted"] == n_parts
    assert part_files(os.path.join(d, "features_parts")) == []
    assert len(os.listdir(summary["archive"])) == n_parts
    pd.testing.assert_frame_equal(pd.read_parquet(os.path.join(d, "features.parquet")), before)
    pd.testing.assert_frame_equal(load_features_from(d), before)

    # a part written after compaction is picked up by readers and the next compaction
    extra = rows[:25]
    fz._write_part(extra, os.path.join(d, "features_parts"), run_id=1800000000, batch_idx=0)
    after = load_features_from(d)
    assert len(after) == len(before) + 25
    compact_features.compact(d)
    pd.testing.assert_frame_equal(load_features_from(d), after)
