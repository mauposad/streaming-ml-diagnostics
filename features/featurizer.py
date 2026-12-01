"""
features/featurizer.py

Kafka consumer/producer that turns raw Coinbase ticker messages (ticks.raw)
into a small set of predictive features (ticks.features).

Kept deliberately small: parse -> compute_features() -> produce. The pure
functions at the top have no Kafka dependency, so scripts/replay.py can
import them directly and guarantee replay == live processing.
"""
import argparse
import json
import os
import time
from collections import deque
from datetime import datetime, timedelta, timezone

import pandas as pd

WINDOW_SIZE_SECONDS = 60
FEATURE_COLUMNS = [
    "midprice_returns",
    "spread_normalized",
    "order_book_imbalance",
    "trade_intensity",
]


def parse_ticker_message(raw_value):
    """Extract the fields we need from one Coinbase ticker JSON message."""
    try:
        data = json.loads(raw_value)
        for event in data.get("events", []):
            if event.get("type") in ("update", "snapshot") and "tickers" in event:
                t = event["tickers"][0]
                return {
                    "timestamp": data.get("timestamp"),
                    "price": float(t.get("price", 0)),
                    "best_bid": float(t.get("best_bid", 0)),
                    "best_ask": float(t.get("best_ask", 0)),
                    "best_bid_quantity": float(t.get("best_bid_quantity", 0)),
                    "best_ask_quantity": float(t.get("best_ask_quantity", 0)),
                }
    except (json.JSONDecodeError, KeyError, IndexError, TypeError):
        return None
    return None


def compute_features(tick, previous_midprice=None):
    """Turn one parsed tick into a feature row (no windowing yet)."""
    if tick is None:
        return None
    midprice = (tick["best_bid"] + tick["best_ask"]) / 2
    if previous_midprice and previous_midprice > 0:
        midprice_returns = (midprice - previous_midprice) / previous_midprice
    else:
        midprice_returns = 0.0

    spread = tick["best_ask"] - tick["best_bid"]
    spread_normalized = spread / midprice if midprice > 0 else 0.0

    total_qty = tick["best_bid_quantity"] + tick["best_ask_quantity"]
    imbalance = (
        (tick["best_bid_quantity"] - tick["best_ask_quantity"]) / total_qty
        if total_qty > 0
        else 0.0
    )

    return {
        "timestamp": tick["timestamp"],
        "price": tick["price"],
        "midprice": midprice,
        "midprice_returns": midprice_returns,
        "spread_normalized": spread_normalized,
        "order_book_imbalance": imbalance,
    }


def parse_timestamp(ts_str):
    if ts_str.endswith("Z"):
        ts_str = ts_str[:-1] + "+00:00"
    ts = datetime.fromisoformat(ts_str)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts


class TradeIntensityWindow:
    """Rolling count of ticks in the last WINDOW_SIZE_SECONDS. Shared by
    the live consumer and replay so both compute trade_intensity the same way."""

    def __init__(self, window_seconds=WINDOW_SIZE_SECONDS):
        self._timestamps = deque()
        self._delta = timedelta(seconds=window_seconds)

    def update(self, current_ts):
        window_start = current_ts - self._delta
        while self._timestamps and self._timestamps[0] < window_start:
            self._timestamps.popleft()
        self._timestamps.append(current_ts)
        return len(self._timestamps)


def run_featurizer(broker, topic_in, topic_out, max_messages=None,
                    parquet_path="data/processed/features.parquet", flush_every=25,
                    write_mode="rewrite", parts_dir="data/processed/features_parts",
                    timing_csv=None):
    """Live mode: consume ticks.raw, produce ticks.features, and periodically
    append the same rows to a Parquet file (used by training + drift report).

    [B1] write_mode:
      "rewrite" (original starter-kit behavior): every flush re-reads the whole
                parquet file, concatenates the new rows, and rewrites the file.
      "append"  (B1 change): every flush writes only the new rows as a small
                part file in parts_dir; existing data is never re-read.
    [B1] timing_csv: if set, log one row per flush (diagnostic only)."""
    from quixstreams import Application

    app = Application(
        broker_address=broker,
        consumer_group="featurizer_group",
        auto_offset_reset="earliest",
    )
    producer = app.get_producer()
    window = TradeIntensityWindow()
    previous_midprice = None
    processed = 0
    buffer = []
    os.makedirs(os.path.dirname(parquet_path), exist_ok=True)

    # [B1] diagnostic per-flush timing
    timing_f = None
    if timing_csv:
        os.makedirs(os.path.dirname(timing_csv) or ".", exist_ok=True)
        timing_f = open(timing_csv, "w", buffering=1)
        timing_f.write("wall_time,batch,rows_processed,total_rows,write_ms,batch_ms\n")
    total_rows = _existing_rows(parquet_path)
    batch_idx = 0
    run_id = int(time.time())
    batch_start = time.perf_counter()

    def flush(rows):
        nonlocal total_rows, batch_idx, batch_start
        t0 = time.perf_counter()
        if write_mode == "append":
            _write_part(rows, parts_dir, run_id, batch_idx)
            total_rows += len(rows)
        else:
            total_rows = _append_parquet(rows, parquet_path)
        t1 = time.perf_counter()
        if timing_f:
            timing_f.write(f"{time.time():.3f},{batch_idx},{processed},{total_rows},"
                           f"{(t1 - t0) * 1000:.2f},{(t1 - batch_start) * 1000:.2f}\n")
        batch_idx += 1
        batch_start = t1

    print(f"[featurizer] write_mode={write_mode}, existing rows in {parquet_path}: {total_rows}")
    with app.get_consumer() as consumer:
        consumer.subscribe([topic_in])
        print(f"[featurizer] listening on {topic_in} -> {topic_out}")
        while True:
            msg = consumer.poll(1.0)
            if msg is None:
                # Persist the final partial batch when a replay drains.
                if buffer:
                    flush(buffer)
                    buffer = []
                continue
            if msg.error() is not None:
                print(f"[featurizer] consumer error: {msg.error()}")
                continue

            tick = parse_ticker_message(msg.value())
            if tick is None or not tick.get("timestamp"):
                # This message was intentionally inspected and skipped. Store its
                # offset so Kafka can still report meaningful consumer-group lag.
                consumer.store_offsets(msg)
                continue

            features = compute_features(tick, previous_midprice)
            if features is None:
                continue
            features["trade_intensity"] = window.update(parse_timestamp(tick["timestamp"]))
            previous_midprice = features["midprice"]

            producer.produce(topic=topic_out, key="BTC-USD", value=json.dumps(features))
            buffer.append(features)
            processed += 1

            if len(buffer) >= flush_every:
                flush(buffer)
                print(f"[featurizer] produced {processed} feature rows (flushed {len(buffer)} to parquet)")
                buffer = []

            # get_consumer() does not automatically store consumed offsets.
            # Store only after this message has been handled successfully; the
            # consumer's normal auto-commit interval then publishes group progress.
            consumer.store_offsets(msg)

            if max_messages and processed >= max_messages:
                if buffer:
                    flush(buffer)
                print(f"[featurizer] reached max_messages={max_messages}, exiting")
                break


def _append_parquet(rows, path):
    new_df = pd.DataFrame(rows)
    if os.path.exists(path):
        existing = pd.read_parquet(path)
        new_df = pd.concat([existing, new_df], ignore_index=True)
    new_df.to_parquet(path, engine="pyarrow", index=False)
    return len(new_df)  # [B1] returned for timing log only


def _write_part(rows, parts_dir, run_id, batch_idx):
    """[B1] append mode: write only the new rows as their own small file."""
    os.makedirs(parts_dir, exist_ok=True)
    pd.DataFrame(rows).to_parquet(
        os.path.join(parts_dir, f"part-{run_id}-{batch_idx:06d}.parquet"),
        engine="pyarrow", index=False)


def _existing_rows(path):
    """[B1] row count of an existing parquet file from its metadata (cheap)."""
    if not os.path.exists(path):
        return 0
    import pyarrow.parquet as pq
    return pq.ParquetFile(path).metadata.num_rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Kafka consumer that computes features")
    parser.add_argument("--broker", default=os.environ.get("KAFKA_BROKER", "localhost:9092"))
    parser.add_argument("--topic_in", default="ticks.raw")
    parser.add_argument("--topic_out", default="ticks.features")
    parser.add_argument("--max_messages", type=int, default=None,
                         help="Optional: exit after N messages (handy for smoke tests / grading)")
    # [B1] options; defaults reproduce the original starter-kit behavior
    parser.add_argument("--write_mode", choices=["rewrite", "append"], default="rewrite",
                         help="rewrite = original (re-read + rewrite whole file); append = B1 change")
    parser.add_argument("--timing_csv", default=None,
                         help="Optional: log per-flush write time to this CSV (diagnostic)")
    args = parser.parse_args()
    run_featurizer(args.broker, args.topic_in, args.topic_out, args.max_messages,
                   write_mode=args.write_mode, timing_csv=args.timing_csv)
