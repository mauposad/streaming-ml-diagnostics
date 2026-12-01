# B3 Model Drift Findings

Date: 2026-11-28

## 1. Baseline

The supplied feature code works in its original condition.

- The raw ticker message parses successfully.
- The first computed feature row matches the reference row.
- The spread formula is `(best_ask - best_bid) / midprice`.

## 2. Diagnosis

The comparison used 653 reference rows and 653 current rows.

| Feature | Result |
|---|---|
| `midprice_returns` | Exact match |
| `order_book_imbalance` | Exact match |
| `trade_intensity` | Exact match |
| `spread_normalized` | Current values are 4 times larger |

Means for `spread_normalized`:

- Reference: `1.03638e-06`
- Current: `4.14551e-06`
- Median current/reference ratio: `4`

The other three features have a maximum absolute difference of `0`.

## 3. Hypothesis

The current feature data has a systematic 4x scaling error for
`spread_normalized`.

The hypothesis is false if raw current bid and ask values produce the current
values with the canonical formula.

## 4. Response

Updated `monitoring/drift_report.py` to print, for each feature:

- Maximum absolute difference
- Reference mean
- Current mean
- Exact-match status
- Median current/reference ratio

No change was made to the feature formula. The formula matches the raw sample
and the reference data.

## 5. Validation

Divide current `spread_normalized` values by 4. All four monitored features
then match the reference values within numeric tolerance.

## 6. Evidence

Run:

```bash
python monitoring/drift_report.py \
  --reference data/challenges/b3_reference_features.csv \
  --current data/challenges/b3_current_features.csv
```

The report prints:

```text
midprice_returns: exact_match=True
spread_normalized: exact_match=False, median_current/reference=4
order_book_imbalance: exact_match=True
trade_intensity: exact_match=True
```

## 7. Recommendation and tradeoff

Quarantine the current feature batch. Recompute it from raw bid and ask data
with the existing featurizer. Validate the result before model scoring or
retraining.

Do not change the global normalization formula. A formula change would fix one
bad batch and could corrupt valid data.

The response adds recompute time and delays scoring. Continuing with the
current batch can produce incorrect model inputs and incorrect predictions.

## Post-rerun model evidence

The new artifact contains the expected model, scaler, and four feature names.
The model uses `spread_normalized` with coefficient `-1.36019` after scaling.

The same model was scored with the 653 reference rows and the 653 current rows:

| Input | Mean score | Scores at or above 0.5 |
|---|---:|---:|
| Reference | `0.544754` | `430` |
| Current | `0.526960` | `419` |
| Current after spread correction | `0.544754` | `430` |

The uncorrected current data causes:

- Mean score decrease of `0.0177938`.
- `11` changed threshold decisions.
- Maximum individual score change of `0.3518617`.

After division of current `spread_normalized` by 4, scores match the reference
scores within `4.4e-14`. This supports a feature-data defect, not model drift
from a changed model artifact.

## Implemented repair

Added `monitoring/repair_b3_features.py`.

The repair is safe for the confirmed batch only. It:

1. Requires equal reference and current row counts.
2. Requires exact matches for the other three monitored features.
3. Requires every non-zero spread ratio to be 4.
4. Writes a new output file. It does not overwrite the input.

Run:

```bash
python monitoring/repair_b3_features.py \
  --reference data/challenges/b3_reference_features.csv \
  --current data/challenges/b3_current_features.csv \
  --output data/challenges/b3_current_features_corrected.csv
```

Validation results:

- Repair test: `1 passed`.
- Corrected drift report: all four features match within tolerance.
- Corrected/reference maximum model score difference: `4.4e-14`.

The original current file remains available for audit and rollback. Use the
corrected file only after the repair checks pass. Reject the repair if a future
batch has a different row count, a different affected feature, or a ratio other
than 4.

## Recreate the results

Run all commands from the repository root.

### 1. Run the original drift report

```bash
python monitoring/drift_report.py \
  --reference data/challenges/b3_reference_features.csv \
  --current data/challenges/b3_current_features.csv \
  --out reports/drift_report.html
```

Expected result: `spread_normalized` shows `exact_match=False` and
`median_current/reference=4`. The other three features show a match and a ratio
of `1`.

### 2. Run the repair

```bash
python monitoring/repair_b3_features.py \
  --reference data/challenges/b3_reference_features.csv \
  --current data/challenges/b3_current_features.csv \
  --output data/challenges/b3_current_features_corrected.csv
```

Expected result:

```text
[repair_b3] repaired spread_normalized in 653 rows
```

### 3. Validate corrected features

```bash
python monitoring/drift_report.py \
  --reference data/challenges/b3_reference_features.csv \
  --current data/challenges/b3_current_features_corrected.csv \
  --out reports/b3_corrected_drift_report.html
```

Expected result: all four features show `exact_match=True` and a median ratio
of `1`.

### 4. Run the repair test

```bash
pytest -q monitoring/test_repair_b3_features.py
```

Expected result: `1 passed`.

### 5. Validate model impact

The model artifact must exist at `models/artifacts/model.pkl`.

```bash
python - <<'PY'
import pickle
import numpy as np
import pandas as pd

bundle = pickle.load(open("models/artifacts/model.pkl", "rb"))
cols = bundle["features"]

def score(path):
    data = pd.read_csv(path)
    x = bundle["scaler"].transform(data[cols])
    return bundle["model"].predict_proba(x)[:, 1]

current = score("data/challenges/b3_current_features.csv")
corrected = score("data/challenges/b3_current_features_corrected.csv")
print("mean score change:", float(np.mean(corrected - current)))
print("changed threshold decisions:", int(np.sum((current >= .5) != (corrected >= .5))))
PY
```

Expected results are a positive mean score change of about `0.0177938` and
`11` changed threshold decisions. Keep the original current file and reports as
audit evidence.
