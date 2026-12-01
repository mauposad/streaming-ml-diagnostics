"""
scripts/bench_parquet_write.py  [B1]

Offline check of the hypothesis "the featurizer's parquet write gets slower as
the file grows". For several file sizes, time exactly what the original
_append_parquet does per flush (read whole file + concat 25 rows + rewrite),
and compare with the append-only alternative (write just the 25 new rows).
No Kafka needed.

Usage:
    python scripts/bench_parquet_write.py --out evidence/b1/bench_parquet_write.csv
"""
import argparse
import os
import statistics
import sys
import tempfile
import time

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from make_b1_seed import make_seed  # noqa: E402

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="13000,100000,200000,400000,800000,1200000")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--out", default="evidence/b1/bench_parquet_write.csv")
    a = ap.parse_args()
    new = pd.read_csv("data/challenges/b3_reference_features.csv").iloc[:25]
    budget_ms = 25 / 400 * 1000  # time available per 25-row batch at ~400 msg/s arrival
    rows_out = []
    tmp = tempfile.mkdtemp()
    for n in [int(x) for x in a.sizes.split(",")]:
        p = os.path.join(tmp, "f.parquet")
        make_seed(n).to_parquet(p, index=False)
        rw, ap_ = [], []
        for i in range(a.repeats):
            t = time.perf_counter()
            e = pd.read_parquet(p)
            pd.concat([e, new], ignore_index=True).to_parquet(p, index=False)
            rw.append((time.perf_counter() - t) * 1000)
            t = time.perf_counter()
            new.to_parquet(os.path.join(tmp, f"part-{i}.parquet"), index=False)
            ap_.append((time.perf_counter() - t) * 1000)
        r = dict(file_rows=n, file_kb=os.path.getsize(p) // 1024,
                 rewrite_ms=round(statistics.median(rw), 2),
                 append_ms=round(statistics.median(ap_), 2))
        rows_out.append(r)
        print(f"rows={n:>9,}  size={r['file_kb']:>6} KB  rewrite={r['rewrite_ms']:>7.1f} ms  "
              f"append-only={r['append_ms']:>5.1f} ms  (budget per batch at 400/s ≈ {budget_ms:.0f} ms)")
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    pd.DataFrame(rows_out).to_csv(a.out, index=False)
    print(f"[bench] saved {a.out}")
