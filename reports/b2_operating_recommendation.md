# B2: Separate HTTP Liveness, Dependency Readiness and Functional Scoring

## Baseline, diagnosis and testable hypothesis

A fixed valid scoring request succeeded before fault injection. The supplied override then changed only `MODEL_PATH` from the existing artifact to `model-b2-missing.pkl`. The HTTP process still answered `/health` with 200, and its original Docker probe therefore reported healthy, although `/score` returned 503. The effective path, artifact listing and startup logs localized a deployment-path mismatch.

The hypothesis was that correcting the effective path and recreating the scorer would restore the same request using the existing artifact. Continued scoring failure after those changes would show that the path mismatch was not a sufficient explanation. The observed repair restored scoring without retraining. [Configured path](../evidence/b2/broken-original/model-path.txt), [artifact listing](../evidence/b2/broken-original/model-files.txt), [diagnostic logs](../evidence/b2/broken-original/scorer-logs.txt), [baseline score](../evidence/b2/baseline/score.txt), [failed score](../evidence/b2/broken-original/score.txt), [repaired score](../evidence/b2/repaired-original/score.txt)

## Bounded response and validation

A separate `/ready` endpoint requires both the model and scaler to be loaded. The Docker healthcheck now probes it. The identical missing-path fault was reintroduced after this change.

| Condition | /health | /ready | /score | Docker status |
|---|---|---|---|---|
| Original baseline | 200 | Not implemented | 200 | Healthy |
| Original code, broken path | 200 | Not implemented | 503 | Healthy: false green |
| Original code, path repaired | 200 | Not implemented | 200 | Healthy |
| Hardened code, correct path | 200 | 200 | 200 | Healthy |
| Hardened code, same broken path | 200 | 503 | 503 | Unhealthy |
| Hardened code, recovered | 200 | 200 | 200 | Healthy |

Baseline, repaired and recovered records contain the same prediction, `6.514147292084253e-09`, with `spike=false`. A low score is a successful prediction, not a request failure. The sampled failing streak of eight is a failure count, not eight seconds or an exact detection-latency measurement. [Normal hardened checks](../evidence/b2/hardened-normal/ready.txt), [reintroduced-fault readiness](../evidence/b2/hardened-broken/ready.txt), [failure status](../evidence/b2/hardened-broken/health-summary.txt), [recovered readiness](../evidence/b2/hardened-recovered/ready.txt), [recovered score](../evidence/b2/hardened-recovered/score.txt), [healthy recovery](../evidence/b2/hardened-recovered/health-summary.txt)

## Operating recommendation: actor, pause and resumption

The B2 deployment operator should withhold normal scoring requests when readiness is non-200 or unreachable, while preserving diagnostic requests and evidence. The operator should inspect the effective path, mounted artifact and logs, restore the base configuration, and recreate the process because model loading occurs at startup.

Resume only when: (1) readiness is 200 with both dependency flags true; (2) the fixed functional scoring request succeeds with a finite result and expected structure; (3) the same artifact/input gives the saved baseline result; and (4) Docker reports healthy. If readiness passes but inference fails, requests remain paused and diagnosis continues. Record the verification and decision to resume.

This is a recommended manual procedure. The current Compose setup does not automatically remove traffic, restart or repair the scorer when health fails. Automatic enforcement needs an explicitly implemented consumer of the readiness signal. [Service](../scoring/score_service.py), [deployment configuration](../docker/compose.yaml), [complete runbook](../B2_README.md#tradeoffs-limitations-and-operating-recommendation)

## Startup tradeoff and remaining limits

The existing probe uses a 10-second interval, 5-second timeout, five failures and a 10-second startup grace period. Truthful not-ready during expected initialization is distinct from an incident alert that incorrectly treats startup as failure. More grace or retries can reduce transient alerts but delay genuine-fault notification; extending grace does not fix a wrong path. First-time setup without an artifact is incomplete initialization, not evidence that the readiness check should return success.

Loaded dependencies do not prove feature compatibility, successful inference for every input, or prediction accuracy. A maintained canary request could detect additional failures but adds cost. The saved functional request separately validates the tested inference path; no new live experiment is claimed for this memo revision.

## Consequential AI assistance and verification

The B2 owner accepted an AI-assisted path-repair recommendation after comparing configuration, actual files and failed/recovered request records. The readiness recommendation was accepted with a narrow claim and checked by reintroducing the same fault, comparing readiness/Docker status, and reviewing final recovery. This establishes why the recommendations were accepted and what evidence constrained them; it does not credit an AI explanation as its own verification. [Recorded personal checks and two AI decisions](../B2_README.md#ai-supervision)

Evidence version: B2 documentation and saved experiments reviewed at main commit `fa2c2143246bb86374a0a17e5703934d134f8e8c`. Original experiment records remain unchanged.
