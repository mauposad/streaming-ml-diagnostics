# B2: From HTTP Health to Operational Readiness

## Diagnosis and verified repair

The original scorer remained HTTP-responsive when its configured model path pointed to a nonexistent artifact. GET /health returned HTTP 200, so Docker reported the container as healthy, while the same valid POST /score request returned HTTP 503.

The effective MODEL_PATH and container artifact listing identified a deployment-path mismatch. Restoring the correct configuration and recreating the scorer recovered scoring using the existing artifact. This evidence supports a configuration repair rather than retraining as the response to this fault.

## Detection improvement and results

A separate GET /ready endpoint was added to require both the model and scaler to be loaded. Docker's scorer healthcheck was changed to use this endpoint. Reintroducing the same model-path fault produced readiness HTTP 503 and Docker unhealthy.

| Condition | GET /health | GET /ready | POST /score | Docker status |
|---|---|---|---|---|
| Original code with broken model path | 200 | Not implemented | 503 | Healthy: false green |
| Hardened code with correct path | 200 | 200 | 200 | Healthy |
| Hardened code with the same broken path | 200 | 503 | 503 | Unhealthy |
| Hardened code after recovery | 200 | 200 | 200 | Healthy |

The fixed request returned the same saved prediction in the baseline and recovery records. This establishes representative functional recovery, not general prediction accuracy. The recorded failing streak is a failure count, not an exact detection-latency measurement.

## Operating recommendation

The B2 deployment operator should withhold normal scoring requests when readiness fails, preserve diagnostic evidence, inspect the effective model path and mounted artifact, and repair the configuration.

Normal requests should resume only after readiness returns 200 with both dependency flags true, the fixed scoring request succeeds with the expected output, and Docker reports healthy. If the same artifact and input are used, the prediction should agree with the saved baseline.

These are recommended manual actions. The current Compose deployment records health status but does not automatically remove traffic or repair an unhealthy service.

Expected startup may produce a truthful not-ready response. An overly aggressive incident policy can create startup false alarms; longer grace periods and more retries reduce transient alerts but can delay detection of genuine failures. Missing artifacts during first-time setup should be distinguished from an incorrect model path after setup. A longer grace period does not fix that configuration fault.

## Evidence and limits

The experiment supports detection of the tested missing-artifact condition. Readiness checks loaded dependencies; it does not establish feature compatibility, successful inference for every input or model accuracy.

Key evidence:

- [Broken effective path](../evidence/b2/broken-original/model-path.txt) and [actual artifact listing](../evidence/b2/broken-original/model-files.txt).
- [Original failed score](../evidence/b2/broken-original/score.txt) and [score after configuration repair](../evidence/b2/repaired-original/score.txt).
- [Repeated-fault readiness](../evidence/b2/hardened-broken/ready.txt) and [Docker unhealthy status](../evidence/b2/hardened-broken/health-summary.txt).
- Final recovered [readiness](../evidence/b2/hardened-recovered/ready.txt), [score](../evidence/b2/hardened-recovered/score.txt) and [healthy status](../evidence/b2/hardened-recovered/health-summary.txt).
- [Full reproduction instructions, operating procedure and AI-supervision account](../B2_README.md).