"""
scripts/compact_features.py  [B1]

Compaction for the append-only layout: fold the small part files back into
data/processed/features.parquet so readers see one file again and the number
of files stays bounded.

Steps (one run = one compaction):
  1. Snapshot the list of part files that exist right now.
  2. Read base file + exactly those parts (same order readers use).
  3. Write the combined rows to a temporary file and read it back; abort
     unless it is frame-equal to what was read in step 2.
  4. Atomically replace features.parquet with the temporary file (os.replace).
  5. Move the snapshotted parts into features_parts_compacted/<timestamp>/
     (kept, not deleted, so the step can be audited or undone).

Parts written by a running append-mode featurizer after step 1 are left in
place for the next compaction, and append mode never rewrites features.parquet,
so compaction does not race with the featurizer's writes. Readers that run
between steps 4 and 5 would briefly see the snapshotted rows twice; schedule
compaction when no training or monitoring job is reading, or accept that window.
Do NOT use this with --write_mode rewrite (that mode owns features.parquet).

Usage:
    python scripts/compact_features.py                    # data/processed
    python scripts/compact_features.py --dir data/processed --min_parts 100
"""
import argparse
import os
import shutil
import sys
import time

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from features.feature_store import BASE_FILE, PARTS_DIR, part_files  # noqa: E402


def compact(data_dir="data/processed", min_parts=1):
    base = os.path.join(data_dir, BASE_FILE)
    parts_dir = os.path.join(data_dir, PARTS_DIR)
    parts = part_files(parts_dir)                       # 1. snapshot
    if len(parts) < min_parts:
        print(f"[compact] {len(parts)} part files (< {min_parts}); nothing to do")
        return None

    frames = [pd.read_parquet(base)] if os.path.exists(base) else []
    base_rows = len(frames[0]) if frames else 0
    frames += [pd.read_parquet(p) for p in parts]       # 2. read
    combined = pd.concat(frames, ignore_index=True)

    tmp = base + ".compacting.tmp"                      # 3. write + verify
    combined.to_parquet(tmp, engine="pyarrow", index=False)
    pd.testing.assert_frame_equal(pd.read_parquet(tmp), combined)

    os.replace(tmp, base)                               # 4. atomic swap

    archive = os.path.join(data_dir, "features_parts_compacted", time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(archive, exist_ok=True)                 # 5. archive snapshotted parts
    for p in parts:
        shutil.move(p, os.path.join(archive, os.path.basename(p)))

    summary = dict(base_rows_before=base_rows, parts_compacted=len(parts),
                   rows_after=len(combined), archive=archive)
    print(f"[compact] {base_rows} base rows + {len(parts)} part files "
          f"-> {len(combined)} rows in {base}; parts moved to {archive}")
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Fold append-mode part files into features.parquet")
    ap.add_argument("--dir", default="data/processed")
    ap.add_argument("--min_parts", type=int, default=1,
                    help="Skip unless at least this many part files exist")
    a = ap.parse_args()
    compact(a.dir, a.min_parts)
