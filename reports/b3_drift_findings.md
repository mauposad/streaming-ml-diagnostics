# B3 Model Drift Findings

## Supporting evidence

| Artifact | What to check |
|---|---|
| [Reference input · b3_reference_features.csv](../data/challenges/b3_reference_features.csv) | Baseline features for the 653 timestamps used in the score comparison. |
| [Current input · b3_current_features.csv](../data/challenges/b3_current_features.csv) | As-supplied features scored at the same timestamps. |
| [Monitoring output · drift_report.html](drift_report.html) | Feature distributions for those two inputs, including the shift in `spread_normalized`. |

The [decision comparison](#3-diagnostic-experiment-and-decision-impact) gives the threshold and crossing counts. The [reproduction steps](#5-reproduce-the-checks) show how to calculate them from the two inputs.

## 1. Diagnosis

Across 653 timestamp-matched rows, each current `spread_normalized` value is four times its reference value within floating-point tolerance. The other three model inputs match row for row. With the same model and a threshold of 0.5, the spread difference changes 11 decisions. Whether the current export used the intended spread definition remains open.

| Model input | Reference vs. current |
|---|---|
| `midprice_returns` | Identical |
| `order_book_imbalance` | Identical |
| `trade_intensity` | Identical |
| `spread_normalized` | Mean rises from `1.03638e-06` to `4.14551e-06`. Median current/reference ratio is 4. |

## 2. Source calculation and units

The starter featurizer computes `midprice = (best_ask + best_bid) / 2` and `spread_normalized = (best_ask - best_bid) / midprice`. Bid, ask, and midprice use the same price unit, so the result is a dimensionless fraction of midprice. The training code takes this feature from the feature table and fits a scaler. The scorer applies the saved scaler to the submitted value. Neither step converts quote units. [Featurizer](../features/featurizer.py) · [Training](../models/train_baseline.py) · [Scorer](../scoring/score_service.py)

All 653 ticker timestamps in the supplied sample match both exports one to one. Trade price and midprice agree at each timestamp. Recomputing the spread from those raw bids and asks reproduces all 653 reference values within tolerance. Every current value is four times the recomputed spread. For example, the first quote has bid 101653.12 and ask 101653.13. Its spread divided by midprice is about `9.83738e-08`, and the current CSV records `3.93495e-07`. [Raw ticks](../data/sample/sample_ticks.jsonl) · [Reference CSV](../data/challenges/b3_reference_features.csv) · [Current CSV](../data/challenges/b3_current_features.csv)

The raw sample and both CSVs first appear together in commit `e4ec31d`. The starter featurizer writes Parquet. The challenge guide identifies the CSVs as supplied datasets. In the available repository history, there is no generator or run record for the original current CSV that identifies its input quotes, transformation, or declared units. The matching records make a scale mismatch plausible. To establish it, trace the current export to its input snapshot and calculation, then check the output units against the feature definition used in training. If its authoritative quotes reproduce the larger spread under that definition, the increase is genuine. [Challenge support](../CHALLENGE_SUPPORT.md#b3--healthy-but-wrong)

## 3. Diagnostic experiment and decision impact

For each timestamp, we scored the reference row and the as-supplied current row with the same model and scaler. The reference decision is the comparator. A score **at or above 0.5** counts as a predicted volatility spike. A score below 0.5 counts as a negative decision. We counted a timestamp once if those two decisions differed.

For the diagnostic experiment, we divided only the current spread by four in a working copy and scored the same rows again.

| Input | Mean score | Rows scoring at or above 0.5 |
|---|---:|---:|
| Reference | 0.544754 | 430 |
| Current as supplied | 0.526960 | 419 |
| Current with spread divided by four | 0.544754 | 430 |

From reference to current, 11 rows crossed below 0.5 and none crossed upward. The mean score fell by 0.0177938 and the largest individual change was 0.351862. In the experiment, all 11 decisions returned to their reference side of the threshold and every score returned to within `4.4e-14` of its reference value. This accounts for the observed score movement. Determining whether any changed decision missed a volatility spike requires comparing it with the subsequent outcome for that row.

## 4. Operational recommendation

| Action | Evidence and response |
|---|---|
| Continue monitoring now | While export provenance is unresolved, keep the original batch for investigation. Track spread distributions, score distributions, and the share crossing 0.5 in subsequent batches. As volatility-spike outcomes mature, review the changed calls and measure precision and recall at 0.5. If source checks validate the current values and performance stays within operating tolerances, continue monitoring. |
| Correct a verified feature error | If the export record and authoritative bids and asks establish that the delivered values violate the model's input definition, fix the calculation or unit conversion at its source. Recompute the affected rows from the quotes, verify them against the agreed formula, and rescore. Agreement with reference scores alone cannot authorize a backfill. |
| Consider retraining | If the source and units check out and labeled performance falls below operating tolerances across successive windows, evaluate a retrained candidate on a later held-out period. Adopt it only if it improves the relevant operating metrics over the existing model. |

## 5. Reproduce the checks

From the repository root, generate the drift report with the original inputs.

```bash
python monitoring/drift_report.py \
  --reference data/challenges/b3_reference_features.csv \
  --current data/challenges/b3_current_features.csv \
  --out reports/drift_report.html
```

The check below aligns rows by timestamp, recomputes the raw-quote spread with the starter featurizer, and reruns the scoring experiment in memory. The score results above use the saved bundle at `models/artifacts/model.pkl`.

```python
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from features.featurizer import compute_features, parse_ticker_message

with Path("data/sample/sample_ticks.jsonl").open() as lines:
    ticks = (parse_ticker_message(line) for line in lines)
    quotes = pd.DataFrame(compute_features(tick) for tick in ticks if tick is not None)
quotes = quotes.set_index("timestamp")
assert quotes.index.is_unique

def load_export(name):
    frame = pd.read_csv(f"data/challenges/b3_{name}_features.csv").set_index("timestamp")
    assert frame.index.is_unique and set(frame.index) == set(quotes.index)
    frame = frame.loc[quotes.index]
    np.testing.assert_allclose(frame[["price", "midprice"]], quotes[["price", "midprice"]],
                               rtol=1e-14, atol=0)
    return frame

reference = load_export("reference")
current = load_export("current")
spread = "spread_normalized"
np.testing.assert_allclose(reference[spread], quotes[spread], rtol=1e-11, atol=0)
np.testing.assert_allclose(current[spread], 4 * quotes[spread], rtol=1e-11, atol=0)

with Path("models/artifacts/model.pkl").open("rb") as artifact:
    bundle = pickle.load(artifact)

def score(frame):
    inputs = bundle["scaler"].transform(frame[bundle["features"]])
    return bundle["model"].predict_proba(inputs)[:, 1]

other_inputs = [column for column in bundle["features"] if column != spread]
pd.testing.assert_frame_equal(reference[other_inputs], current[other_inputs])
trial = current.copy()
trial[spread] /= 4
ref_scores, cur_scores, trial_scores = map(score, (reference, current, trial))
for name, scores in zip(("reference", "current", "trial"), (ref_scores, cur_scores, trial_scores)):
    print(name, len(scores), scores.mean(), (scores >= 0.5).sum())
print("downward crossings", ((ref_scores >= 0.5) & (cur_scores < 0.5)).sum())
print("upward crossings", ((ref_scores < 0.5) & (cur_scores >= 0.5)).sum())
print("changed reference/current decisions", ((ref_scores >= 0.5) != (cur_scores >= 0.5)).sum())
print("largest reference/trial difference", np.abs(ref_scores - trial_scores).max())
```

The earlier helper `monitoring/repair_b3_features.py` and its saved output `b3_current_features_corrected.csv` use historical filenames. That CSV contains the divide-by-four trial. Its role is limited to reproducing the diagnostic comparison.
