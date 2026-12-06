"""
features/feature_store.py  [B1]

One place to read the featurizer's persisted feature rows, whichever layout
the featurizer wrote them in:

  rewrite layout (original):  data/processed/features.parquet holds every row.
  append layout  (B1 change): data/processed/features.parquet holds the rows
                              that existed before (e.g. the B1 seed or a
                              compacted history), and every later flush is a
                              small file data/processed/features_parts/part-*.parquet.

Readers (training, monitoring, compaction) call load_features(); they do not
need to know which layout produced the data. Row order is preserved: the
base file first, then part files in the order they were written (file names
are part-<run_id>-<batch:06d>.parquet, so a name sort is a write-order sort).
"""
import glob
import os

import pandas as pd

DEFAULT_DIR = "data/processed"
BASE_FILE = "features.parquet"
PARTS_DIR = "features_parts"


def part_files(parts_dir):
    """Part files in write order."""
    return sorted(glob.glob(os.path.join(parts_dir, "part-*.parquet")))


def load_features(base_path=os.path.join(DEFAULT_DIR, BASE_FILE),
                  parts_dir=os.path.join(DEFAULT_DIR, PARTS_DIR)):
    """Base file (if present) followed by all part files (if any)."""
    frames = []
    if os.path.exists(base_path):
        frames.append(pd.read_parquet(base_path))
    frames.extend(pd.read_parquet(p) for p in part_files(parts_dir))
    if not frames:
        raise FileNotFoundError(f"no feature data at {base_path} or {parts_dir}/part-*.parquet")
    return pd.concat(frames, ignore_index=True)


def load_features_from(path):
    """Accept either a processed-data directory (reads both layouts) or a single
    .parquet file (reads only that file). Warn if a single file is given while
    part files sit next to it, because those rows would be silently skipped."""
    if os.path.isdir(path):
        return load_features(os.path.join(path, BASE_FILE), os.path.join(path, PARTS_DIR))
    sibling_parts = os.path.join(os.path.dirname(path), PARTS_DIR)
    if part_files(sibling_parts):
        print(f"[feature_store] WARNING: reading only {path}; {len(part_files(sibling_parts))} "
              f"part files in {sibling_parts} are NOT included. Pass the directory instead.")
    return pd.read_parquet(path)
