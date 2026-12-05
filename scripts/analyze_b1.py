"""
scripts/analyze_b1.py  [B1]

Recompute every B1 number in the report from the saved evidence, with the
measurement windows and unit conversions stated explicitly.

Units
  Kafka offsets / LAG count RAW messages on ticks.raw (including the
  subscription/heartbeat messages the featurizer skips). The featurizer's
  batches_*.csv counts FEATURE ROWS. The B1 workload is 15,640 raw messages
  -> 13,060 feature rows, so 1 feature row ≈ 1.198 raw messages.

Windows (per trial, from lag_<label>.csv; samples every ~2 s)
  replay window : samples with a numeric LAG while LOG-END-OFFSET < 15,640
                  (first samples show "-" until featurizer_group registers)
  drain window  : from the first sample with LOG-END-OFFSET = 15,640 to the
                  first sample with LAG = 0 (resolution = sampling interval)
  arrival rate  : least-squares slope of LOG-END-OFFSET over the replay window
  consume rate  : slope of CURRENT-OFFSET over the replay window
  lag trend     : slope of LAG over the replay window (CURRENT-OFFSET moves in
                  ~5 s auto-commit steps, so short windows are noisy)

Write-time budget (per 25-row flush)
  budget_ms = 25 rows × 1.198 raw/row ÷ arrival raw/s × 1000
  ≈ 75 ms at ~400 raw/s (Mac) and ≈ 65 ms at ~460 raw/s (WSL).
  (The earlier "62 ms" treated 25 feature rows as 25 raw messages.)

Usage
  python scripts/analyze_b1.py                       # prints tables, writes evidence/b1/summary_b1.md
  python scripts/analyze_b1.py --plot                # also regenerates evidence/b1/figs/*.png (needs matplotlib)
"""
import argparse
import os

import numpy as np
import pandas as pd

EV = "evidence/b1"
RAW_TOTAL = 15640
FEATURE_ROWS = 13060
RAW_PER_ROW = RAW_TOTAL / FEATURE_ROWS
FLUSH = 25

TRIALS = [  # label, machine, write mode, replay `real` seconds from replay_<label>.log
    ("before_seed400k", "Mac (Apple Silicon)", "rewrite"),
    ("after_seed400k", "Mac (Apple Silicon)", "append"),
    ("final_rewrite", "Linux WSL2 (16 vCPU)", "rewrite"),
    ("final_append", "Linux WSL2 (16 vCPU)", "append"),
]
BASELINES = [  # empty starting file, documented rate, no write-mode flag yet
    # replay `real` seconds were recorded by hand (no replay log saved): notes.md Run 1, team speed-test table
    ("baseline_run1", "Mac (Apple Silicon)", 39.1),
    ("yitong_rate500", "MacBook Pro M4", 39.16),
]


def read_lag(label):
    l = pd.read_csv(os.path.join(EV, f"lag_{label}.csv"))
    l = l[l["lag"].astype(str) != "-"].copy()
    for c in ("lag", "current_offset", "log_end_offset"):
        l[c] = l[c].astype(int)
    return l


def slope(x, y):
    return float(np.polyfit(x, y, 1)[0]) if len(x) >= 3 else float("nan")


def replay_real_seconds(label):
    p = os.path.join(EV, f"replay_{label}.log")
    if not os.path.exists(p):
        return float("nan")
    for line in open(p):
        if line.startswith("real"):
            m, s = line.split()[1].rstrip("s").split("m")
            return int(m) * 60 + float(s)
    return float("nan")


def drain_text(m):
    d, step = m["drain_s"], m["sample_step_s"]
    if not np.isfinite(d):
        return ""
    return f"< {step:.0f} (same sample)" if d == 0 else f"≤ {d:.0f}"


def lag_metrics(label):
    l = read_lag(label)
    rep = l[l["log_end_offset"] < RAW_TOTAL]
    done = l[l["log_end_offset"] >= RAW_TOTAL]
    t_full = done["elapsed_s"].min() if len(done) else np.nan
    zero = l[(l["lag"] == 0) & (l["elapsed_s"] >= t_full)]
    t_zero = zero["elapsed_s"].min() if len(zero) else np.nan
    return dict(
        replay_samples=len(rep),
        replay_window_s=f"{rep['elapsed_s'].min()}–{rep['elapsed_s'].max()}" if len(rep) else "",
        arrival_raw_s=slope(rep["elapsed_s"], rep["log_end_offset"]),
        consume_raw_s=slope(rep["elapsed_s"], rep["current_offset"]),
        lag_trend_raw_s=slope(rep["elapsed_s"], rep["lag"]),
        peak_lag=int(l["lag"].max()),
        drain_s=(t_zero - t_full) if np.isfinite(t_full) and np.isfinite(t_zero) else np.nan,
        replay_real_s=replay_real_seconds(label),
        sample_step_s=float(np.median(np.diff(l["elapsed_s"]))),
    )


def batch_metrics(label):
    b = pd.read_csv(os.path.join(EV, f"batches_{label}.csv"))
    b2 = b.iloc[1:]  # batch 0 includes consumer start-up wait
    dur = b["wall_time"].iloc[-1] - b["wall_time"].iloc[0]
    rows = b["rows_processed"].iloc[-1] - b["rows_processed"].iloc[0]
    return dict(
        flushes=len(b),
        start_rows=int(b["total_rows"].iloc[0] - (b["rows_processed"].iloc[0])),
        end_rows=int(b["total_rows"].iloc[-1]),
        write_ms_median=b2["write_ms"].median(),
        write_ms_p95=b2["write_ms"].quantile(0.95),
        batch_ms_median=b2["batch_ms"].median(),
        write_share=b2["write_ms"].sum() / b2["batch_ms"].sum(),
        rows_per_s=rows / dur,
        raw_equiv_per_s=rows / dur * RAW_PER_ROW,
    )


def bench_prediction(arrival_raw_s, overhead_ms, seed_rows=400000):
    """Predict lag trend from the offline benchmark alone (Mac numbers)."""
    bench = pd.read_csv(os.path.join(EV, "bench_parquet_write.csv"))
    rewrite_ms = float(np.interp(seed_rows, bench["file_rows"], bench["rewrite_ms"]))
    capacity_raw = FLUSH * RAW_PER_ROW / ((rewrite_ms + overhead_ms) / 1000)
    budget_ms = FLUSH * RAW_PER_ROW / arrival_raw_s * 1000
    crossing = float(np.interp(budget_ms, bench["rewrite_ms"], bench["file_rows"]))
    return rewrite_ms, capacity_raw, arrival_raw_s - capacity_raw, budget_ms, crossing


def fmt(v, nd=0):
    return "" if v is None or (isinstance(v, float) and not np.isfinite(v)) else f"{v:,.{nd}f}"


def main(plot):
    out = ["# B1 summary metrics (generated by scripts/analyze_b1.py)", "",
           f"Units: offsets/LAG in raw messages; batches in feature rows; "
           f"{RAW_TOTAL:,} raw -> {FEATURE_ROWS:,} rows (1 row ≈ {RAW_PER_ROW:.3f} raw).", ""]

    out += ["## Baseline (empty starting file, documented --rate 500)", "",
            "| trial | machine | replay real (s) | arrival (raw/s) | lag trend (raw/s) | peak LAG | drain after LOG-END=15,640 (s) |",
            "|---|---|---|---|---|---|---|"]
    for label, machine, real_s in BASELINES:
        m = lag_metrics(label)
        out.append(f"| {label} | {machine} | {real_s} | {fmt(m['arrival_raw_s'])} | "
                   f"{fmt(m['lag_trend_raw_s'], 0)} | {m['peak_lag']:,} | {drain_text(m)} |")

    out += ["", "## Seeded before/after (400,000-row starting file, --rate 500); compare within a machine only", "",
            "| trial | machine | mode | replay real (s) | replay window (s) | arrival (raw/s) | consume (raw/s) | lag trend (raw/s) | "
            "peak LAG | drain (s) | write ms median / p95 | write share of batch time | throughput rows/s (raw-equiv/s) | budget ms/flush |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    rows = {}
    for label, machine, mode in TRIALS:
        m, b = lag_metrics(label), batch_metrics(label)
        budget = FLUSH * RAW_PER_ROW / m["arrival_raw_s"] * 1000
        rows[label] = (m, b)
        out.append(f"| {label} | {machine} | {mode} | {fmt(m['replay_real_s'], 1)} | {m['replay_window_s']} ({m['replay_samples']} samples) | "
                   f"{fmt(m['arrival_raw_s'])} | {fmt(m['consume_raw_s'])} | {fmt(m['lag_trend_raw_s'], 0)} | "
                   f"{m['peak_lag']:,} | {drain_text(m)} | {fmt(b['write_ms_median'], 1)} / {fmt(b['write_ms_p95'], 1)} | "
                   f"{b['write_share']:.1%} | {fmt(b['rows_per_s'])} ({fmt(b['raw_equiv_per_s'])}) | {fmt(budget, 0)} |")

    m, b = rows["before_seed400k"]
    overhead = b["batch_ms_median"] - b["write_ms_median"]
    rw, cap, pred, budget, crossing = bench_prediction(m["arrival_raw_s"], overhead)
    out += ["", "## Prediction from the offline benchmark (Mac)", "",
            f"- Budget per 25-row flush at {fmt(m['arrival_raw_s'])} raw/s: **{budget:.0f} ms**; "
            f"benchmark rewrite cost crosses it at **~{crossing/1000:,.0f}k rows**.",
            f"- Benchmark rewrite cost at 400k rows: {rw:.1f} ms (+{overhead:.1f} ms non-write per flush) "
            f"-> capacity ≈ {cap:,.0f} raw/s -> predicted lag trend ≈ **+{pred:,.0f} raw/s**.",
            f"- Observed in before_seed400k: **{fmt(m['lag_trend_raw_s'], 0)} raw/s** "
            f"(live median write {fmt(b['write_ms_median'], 1)} ms; p95 {fmt(b['write_ms_p95'], 1)} ms; "
            f"occasional slow writes lower average capacity to {fmt(b['raw_equiv_per_s'])} raw-equiv/s).", "",
            "## Reading notes", "",
            "- Lag-trend slopes use only the replay-window samples (6–12 points at ~2–5 s). CURRENT-OFFSET advances in "
            "~5 s auto-commit steps, so short windows are noisy: e.g. final_append's +96 raw/s comes from 6 sawtooth "
            "samples, while its peak LAG, drain time and whole-run throughput (≥ arrival) show it kept up.",
            "- Mac phase-2 trials predate the partial-batch flush fix, so they end at 413,050 rows (last 10 rows "
            "unflushed); the WSL final trials end at 413,060.",
            "- Throughput = feature rows written ÷ featurizer active time (first to last flush, including drain).", ""]

    os.makedirs(EV, exist_ok=True)
    path = os.path.join(EV, "summary_b1.md")
    open(path, "w").write("\n".join(out) + "\n")
    print("\n".join(out))
    print(f"[analyze_b1] wrote {path}")
    if plot:
        make_plots(budget, crossing)


def make_plots(budget_ms, crossing):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    figs = os.path.join(EV, "figs")
    os.makedirs(figs, exist_ok=True)
    BL, OR, T, GR = "#2a78d6", "#eb6834", "#52514e", "#e9e7e1"
    plt.rcParams.update({"font.size": 11, "axes.edgecolor": GR, "axes.labelcolor": T, "xtick.color": T,
                         "ytick.color": T, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.grid": True, "grid.color": GR, "figure.dpi": 160})

    bench = pd.read_csv(os.path.join(EV, "bench_parquet_write.csv"))
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.plot(bench.file_rows / 1e3, bench.rewrite_ms, color=OR, lw=2, marker="o", ms=6,
            label="Original: re-read + rewrite whole file")
    ax.plot(bench.file_rows / 1e3, bench.append_ms, color=BL, lw=2, marker="o", ms=6,
            label="Append-only: write 25 new rows")
    ax.axhline(budget_ms, color=T, ls="--", lw=1)
    ax.text(1650, budget_ms + 14, f"budget per 25-row flush at ~400 raw msg/s ≈ {budget_ms:.0f} ms", color=T, fontsize=9)
    ax.axvline(crossing / 1e3, color=T, ls=":", lw=1)
    ax.text(crossing / 1e3 + 40, 560, f"crosses budget\n≈{crossing/1e3:.0f}k rows", color=T, fontsize=9)
    ax.set_xlabel("Rows already in features.parquet (thousands)")
    ax.set_ylabel("Time per flush (ms)")
    ax.set_title("Write cost per flush vs. file size (offline benchmark, Mac)", fontsize=11.5, loc="left")
    ax.legend(frameon=False, loc="upper left")
    fig.tight_layout()
    fig.savefig(os.path.join(figs, "b1_write_time_vs_file_size.png"))

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharey=False)
    for ax, (bef, aft, title) in zip(axes, [("before_seed400k", "after_seed400k", "Mac (Apple Silicon)"),
                                            ("final_rewrite", "final_append", "Linux WSL2 (16 vCPU)")]):
        for label, c, name in [(bef, OR, "rewrite (original)"), (aft, BL, "append-only")]:
            l = read_lag(label)
            ax.plot(l.elapsed_s, l.lag, color=c, lw=2, marker="o", ms=3.5, label=name)
            t_full = l[l.log_end_offset >= RAW_TOTAL].elapsed_s.min()
            ax.axvline(t_full, color=c, ls="--", lw=0.8)
        ax.set_title(f"{title}: LAG, 400k-row seed, --rate 500", fontsize=11, loc="left")
        ax.set_xlabel("Seconds since sampler start (dashed: LOG-END reached 15,640)")
        ax.set_ylabel("featurizer_group LAG (raw messages)")
        ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(os.path.join(figs, "b1_lag_before_after_both_machines.png"))
    print(f"[analyze_b1] figures written to {figs}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--plot", action="store_true")
    main(ap.parse_args().plot)
