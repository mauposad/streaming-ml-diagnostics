"""Verify the original B3 scoring artifact against the published paired comparison."""
from __future__ import annotations
import argparse
import hashlib
import json
import pickle
import platform
from pathlib import Path
import numpy as np
import pandas as pd
import sklearn

FEATURES = ["midprice_returns", "spread_normalized", "order_book_imbalance", "trade_intensity"]

def main(project: Path, out: Path) -> None:
    artifact = project / "models/artifacts/model.pkl"
    if not artifact.is_file():
        raise SystemExit("Original B3 model is missing: " + str(artifact))
    reference = pd.read_csv(project / "data/challenges/b3_reference_features.csv").set_index("timestamp")
    current = pd.read_csv(project / "data/challenges/b3_current_features.csv").set_index("timestamp")
    assert reference.index.is_unique and current.index.is_unique
    assert set(reference.index) == set(current.index)
    current = current.loc[reference.index]
    assert len(reference) == 653
    pd.testing.assert_frame_equal(reference[[x for x in FEATURES if x != "spread_normalized"]],
                                  current[[x for x in FEATURES if x != "spread_normalized"]])
    trial = current.copy()
    trial["spread_normalized"] /= 4
    with artifact.open("rb") as stream:
        bundle = pickle.load(stream)
    assert list(bundle["features"]) == FEATURES
    classes = list(bundle["model"].classes_)
    positive = classes.index(1)
    def score(frame):
        values = bundle["scaler"].transform(frame[FEATURES])
        scores = bundle["model"].predict_proba(values)[:, positive]
        assert len(scores) == 653 and np.isfinite(scores).all()
        return scores
    ref_scores, cur_scores, trial_scores = map(score, (reference, current, trial))
    decisions = [scores >= 0.5 for scores in (ref_scores, cur_scores, trial_scores)]
    metrics = {
        "rows": 653, "threshold": 0.5,
        "reference_mean": float(ref_scores.mean()), "current_mean": float(cur_scores.mean()),
        "trial_mean": float(trial_scores.mean()),
        "reference_positive": int(decisions[0].sum()), "current_positive": int(decisions[1].sum()),
        "trial_positive": int(decisions[2].sum()),
        "changed_decisions": int((decisions[0] != decisions[1]).sum()),
        "downward_crossings": int((decisions[0] & ~decisions[1]).sum()),
        "upward_crossings": int((~decisions[0] & decisions[1]).sum()),
        "mean_score_decrease": float((ref_scores - cur_scores).mean()),
        "maximum_individual_change": float(np.abs(ref_scores - cur_scores).max()),
        "maximum_reference_trial_difference": float(np.abs(ref_scores - trial_scores).max()),
    }
    checks = {
        "rounded_means_match": [f"{s.mean():.6f}" for s in (ref_scores, cur_scores, trial_scores)]
                              == ["0.544754", "0.526960", "0.544754"],
        "positive_counts_match": [int(x.sum()) for x in decisions] == [430, 419, 430],
        "decision_crossings_match": [metrics["changed_decisions"], metrics["downward_crossings"],
                                    metrics["upward_crossings"]] == [11, 11, 0],
        "rounded_mean_change_matches": f"{metrics['mean_score_decrease']:.7f}" == "0.0177938",
        "rounded_maximum_change_matches": f"{metrics['maximum_individual_change']:.6f}" == "0.351862",
        "reference_trial_bound_matches": metrics["maximum_reference_trial_difference"] <= 4.4e-14,
    }
    report = {
        "artifact_sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
        "environment": {"python": platform.python_version(), "numpy": np.__version__,
                        "pandas": pd.__version__, "scikit_learn": sklearn.__version__},
        "metrics": metrics, "historical_checks": checks, "all_historical_checks_match": all(checks.values())
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "b3_artifact_verification.json").write_text(json.dumps(report, indent=2) + "\n")
    pd.DataFrame({"timestamp": reference.index, "reference_score": ref_scores,
                  "current_score": cur_scores, "diagnostic_trial_score": trial_scores,
                  "reference_decision": decisions[0], "current_decision": decisions[1],
                  "diagnostic_trial_decision": decisions[2]}).to_csv(out / "b3_paired_scores.csv", index=False)
    print(json.dumps(report, indent=2))
    if not all(checks.values()):
        raise SystemExit("Historical comparison differs; review evidence before final packaging.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[1]
    default_project = root if (root / "scoring/score_service.py").is_file() else root / "project"
    parser.add_argument("--project", type=Path, default=default_project)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    main(args.project, args.out)
