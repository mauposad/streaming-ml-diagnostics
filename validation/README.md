# Supplemental submission verification

These files record checks performed while assembling the submission on December 6, 2026. They supplement, and do not replace, the archived experiment evidence in `project/evidence/`.

In the GitHub checkout, the original experiment evidence is in `evidence/` at the repository root. In the submitted ZIP, it is in `project/evidence/`. The two verification scripts detect either layout; their only changes from the ZIP copies are project-path compatibility. The saved JSON/CSV records remain unchanged from the submission.

## Run from the GitHub repository root

Use Python 3.12 and install `validation/requirements-verified.txt` in a separate virtual environment. Preserve the supplied `models/artifacts/model.pkl`; retraining replaces the artifact required for this comparison.

```bash
python validation/verify_b3_artifact.py --out /tmp/trackb-validation
python validation/verify_b2_service.py
```

The B3 command writes new results to the specified output directory. The B2 command writes `validation/b2_service_verification.json`; preserve that historical record or use a disposable checkout before rerunning. These checks do not start Docker or rerun the B1 workload.

## Included records

- `verify_b3_artifact.py`: repeat the 653-row B3 paired score comparison using the supplied model and original CSVs.
- `b3_artifact_verification.json`: exact metrics, artifact SHA-256, environment versions, and all six historical checks passing.
- `b3_paired_scores.csv`: row-level reference, current, and diagnostic-trial scores/threshold decisions.
- `verify_b2_service.py`: check existing scorer routes via Flask's in-process test client, with the packaged model, missing model, and recovery. No Docker service is launched.
- `b2_service_verification.json`: response bodies/statuses, normal/recovery equality, and the explicit difference from the earlier B2 historical canary probability.
- `project_test_results.json`: four passing B1/B3 tests from the packaged project.
- `requirements-verified.txt`: exact installed validation dependencies. Python 3.12.16, NumPy 1.26.4, pandas 2.3.3, and scikit-learn 1.9.1 were used.
- `submission_requirement_review.json`: the December 6 submission checklist and B1 CSV spot checks. Paths and scope refer to the submitted ZIP.

The uploaded B3 model was downloaded from the pinned GitHub commit, not regenerated. Matching its B3 results does not establish labeled model accuracy or the provenance of the current export. The original B2 numerical score is retained as historical evidence from the archived runs. The B2 check here validates capability/fault/recovery behavior using the packaged B3 model, whose canary scalar differs; exact equality to the older B2 probability is not claimed.
