# B2 — Green but Broken: reproduction, results, and explanation

## Scope and environment

B2 investigates an HTTP scorer that reports healthy while prediction requests fail. The work covered a working baseline, controlled fault injection, diagnosis, configuration repair, readiness hardening, and repeated functional checks.

Experiment date: November 18, 2026. Local Python: 3.12.16. Scorer container Python: 3.11.18. Docker Engine: 29.9.3. Docker Compose: 5.7.0. Commands below run from the repository root.

## Diagnosis and hypothesis

The supplied docker/compose.b2-broken.yaml overrides MODEL_PATH with /app/models/artifacts/model-b2-missing.pkl. The actual artifact is /app/models/artifacts/model.pkl.

Before the change:
- Container logs reported the missing artifact and continued HTTP startup.
- GET /health returned HTTP 200 with model_loaded=false.
- Docker marked the scorer healthy because its probe only checked the successful HTTP response.
- The same valid POST /score that worked in the baseline returned HTTP 503.

The artifact existed and had already served a successful prediction. Therefore, the investigation pointed to a deployment-path mismatch.

**Hypothesis:** the wrong model path prevents model loading, while the HTTP-only health probe produces a false healthy status. Correcting the path and recreating the process should restore scoring.

**Falsifying observation:** if the corrected effective path and a recreated scorer still fail to restore the same valid scoring request, the path mismatch is not a sufficient explanation and additional diagnosis is needed.

## Repair and implementation

Recreating the scorer with the base Compose configuration restored the correct model path and HTTP 200 scoring. The existing artifact was used; no further training was needed for the repair. Model loading happens at process startup, so restarting an unchanged broken deployment would repeat the configuration fault.

Two implementation changes were made:
1. scoring/score_service.py: add GET /ready. It returns HTTP 200 only when both the model and scaler are loaded; otherwise HTTP 503. The response includes both dependency flags.
2. docker/compose.yaml: change only the scorer healthcheck URL from /health to /ready. Keep interval=10s, timeout=5s, retries=5, and start_period=10s.

The supplied broken override remains unchanged for repeatable fault injection.

## Observed results

| Condition | GET /health | GET /ready | POST /score | Docker status |
|---|---|---|---|---|
| Original baseline | 200, model loaded | Not implemented | 200 | healthy |
| Original code + broken path | 200, model not loaded | Not implemented | 503 | healthy (false green) |
| Original code after path repair | 200, model loaded | Not implemented | 200 | healthy |
| Hardened code + correct path | 200 | 200 | 200 | healthy |
| Hardened code + same broken path | 200 | 503 | 503 | unhealthy |
| Hardened code after final recovery | 200 | 200 | 200 | healthy |

The fixed request returned score=6.514147292084253e-09 and spike=false in the baseline and after recovery. A low score is a valid prediction, not a request failure. The sampled hardened-fault failing streak was eight; this is a failure count, not an exact detection-latency measurement.

## Reproduction

First follow the root README to install dependencies, start the stack, replay the sample, generate features, and run the provided training script. The original baseline used 782 replayed messages and 400 generated feature rows. The scorer needs models/artifacts/model.pkl, which is generated locally and mounted into the container. On a fresh setup, the improved scorer is expected to be not ready until training creates the artifact and the scorer is restarted.

The pre-change reference commit is recorded in evidence/b2/base-commit.txt. To reproduce the original false-green behavior, inspect that commit in a separate checkout and apply the supplied fault override after completing its baseline setup. The instructions below exercise the improved version.

Build and start the improved scorer using the correct configuration:

~~~bash
docker compose -f docker/compose.yaml up -d --build --force-recreate scorer
~~~

Check liveness, readiness, and actual scoring:

~~~bash
curl -sS -i http://localhost:8000/health
curl -sS -i http://localhost:8000/ready
curl -sS -i -X POST http://localhost:8000/score -H 'Content-Type: application/json' -d '{"midprice_returns":0.001,"spread_normalized":0.0002,"order_book_imbalance":0.1,"trade_intensity":12}'
docker compose -f docker/compose.yaml ps
~~~

All three endpoints should return HTTP 200. Allow Docker's first probe to run before expecting healthy.

Inject the same controlled model-path fault:

~~~bash
docker compose -f docker/compose.yaml -f docker/compose.b2-broken.yaml up -d --force-recreate scorer
~~~

Repeat the same endpoint checks. Expected: /health 200, /ready 503, /score 503. Allow the startup grace period and consecutive-failure threshold to elapse before expecting unhealthy.

Collect configuration and diagnostic evidence as needed:

~~~bash
docker compose -f docker/compose.yaml -f docker/compose.b2-broken.yaml config
docker compose -f docker/compose.yaml logs --no-color --tail 100 scorer
docker compose -f docker/compose.yaml exec -T scorer printenv MODEL_PATH
docker compose -f docker/compose.yaml exec -T scorer ls -l /app/models/artifacts
docker inspect scorer --format '{{json .Config.Healthcheck}}'
docker inspect scorer --format '{{json .State.Health}}'
~~~

Restore the base configuration and repeat the endpoint and container checks:

~~~bash
docker compose -f docker/compose.yaml up -d --force-recreate scorer
~~~

## Evidence map

All evidence is under evidence/b2/.

| Directory | Purpose |
|---|---|
| baseline | Original healthy container and successful real scoring request |
| broken-original | False-green symptom, logs, effective configuration, model path, and actual files |
| repaired-original | Correct path, successful model loading, and restored scoring |
| hardened-normal | New readiness endpoint, successful scoring, and actual probe configuration |
| hardened-broken | Same fault detected by readiness and Docker; raw health-probe history |
| hardened-recovered | Final recovered endpoint responses, model path, and refreshed container status |

## Tradeoffs, limitations, and operating recommendation

The readiness check detects whether the model and scaler are loaded. It does not execute canary inference, establish feature compatibility for every request, or assess prediction accuracy. The saved POST /score requests provide separate evidence of representative functional inference.

The following manual operating procedure is recommended for this local prototype. The November 18 experiments demonstrate repair, detection and scoring recovery; they do not demonstrate automated traffic gating.

### Responsible actor and failure response

The B2 deployment operator is responsible for checking readiness, withholding normal scoring requests during failure, investigating the cause, and authorizing resumption.

If /ready returns a non-200 response or cannot be reached, the operator should pause normal scoring requests. Diagnostic requests may continue. The operator should preserve the readiness response, Docker health status, scorer logs, effective MODEL_PATH and artifact listing.

For the demonstrated fault, the operator should compare MODEL_PATH with the mounted artifact, restore the correct configuration, and recreate the scorer process. Model loading occurs at startup, so restarting a deployment with the same incorrect path does not repair the configuration. Retraining was unnecessary for this fault because the existing artifact worked after the path correction.

### Conditions for resuming scoring

The operator should resume normal requests only after:

1. /ready returns HTTP 200 with both model_loaded=true and scaler_loaded=true.
2. The fixed representative POST /score request returns HTTP 200 with a finite score and the expected response structure.
3. When the same artifact and request are used, the prediction agrees with the saved baseline.
4. Docker reports the scorer as healthy.

If readiness passes but functional scoring fails, requests should remain paused while diagnosis continues. The operator should record the verification results and decision to resume.

### Startup and alert tradeoff

The existing healthcheck uses interval=10s, timeout=5s, retries=5 and start_period=10s. During expected initialization, a not-ready response can be correct behavior. An incident alert that treats normal initialization as an unexpected failure can therefore be a false alarm.

Docker excludes qualifying failures during the startup grace period from the consecutive-failure threshold. A longer grace period or more retries can reduce transient startup alerts but delay notification of genuine failures. These settings do not establish an exact measured detection latency. See the [Docker HEALTHCHECK documentation](https://docs.docker.com/reference/dockerfile/#healthcheck).

First-time setup without a trained artifact is incomplete initialization. An incorrect MODEL_PATH after setup is a deployment fault. Extending the startup grace period does not repair that fault, and readiness should not return success merely to suppress alerts.

### Implementation boundary

Docker health status does not automatically block traffic or repair this deployment. The pause-and-resume actions above are a recommended human procedure. Automatic routing, restart or client-side gating would require an explicitly implemented and tested mechanism.

Synthetic inference could detect failures beyond missing dependencies, but would add computation and require a maintained representative request. The current recommendation is to retain lightweight dependency readiness and perform a separate functional scoring check before resuming use.

## AI supervision

AI assisted with diagnosis, implementation suggestions and written interpretation. I reviewed the saved evidence to distinguish a plausible explanation from a verified result. The evidence review described below does not claim that the live experiment was repeated for this report revision.

| AI recommendation | Decision and reasoning | Personal verification and saved evidence |
|---|---|---|
| Restore the correct MODEL_PATH and recreate the scorer | Accepted because the artifact already existed and the deployment pointed to a different filename. Retraining would not repair an incorrect deployment path. | I compared [the broken path](evidence/b2/broken-original/model-path.txt) with [the artifact listing](evidence/b2/broken-original/model-files.txt), then compared [the failed scoring response](evidence/b2/broken-original/score.txt) with [the restored response](evidence/b2/repaired-original/score.txt). These records support the configuration diagnosis and recovery. |
| Add a separate readiness endpoint and use it for Docker health | Accepted with a limited claim: loaded dependencies establish readiness for the tested missing-artifact condition, not general prediction accuracy or automatic traffic blocking. | I inspected /ready in scoring/score_service.py and the healthcheck in docker/compose.yaml. I checked [readiness under the repeated fault](evidence/b2/hardened-broken/ready.txt), [Docker's unhealthy status](evidence/b2/hardened-broken/health-summary.txt), and the recovered [readiness](evidence/b2/hardened-recovered/ready.txt), [scoring](evidence/b2/hardened-recovered/score.txt) and [healthy status](evidence/b2/hardened-recovered/health-summary.txt). |

## Oral explanation — English

I was responsible for B2, where the scorer looked healthy but could not provide predictions. I established a working baseline and reproduced the failure using the supplied Compose override. Logs, configuration, and container files showed an incorrect model path. I restored the correct configuration, then added a readiness endpoint checking the model and scaler and updated Docker to use it. Repeating the same failure produced readiness 503 and Docker unhealthy, while restoring the configuration recovered scoring. This improves detection of missing model dependencies; it does not prove model accuracy or automatically block traffic.

## Q&A reminders

| Question | Answer |
|---|---|
| Why not retrain? | The artifact existed and worked after the path correction. |
| Why separate health and readiness? | HTTP responsiveness and loaded model dependencies are different conditions. |
| Would a restart fix the broken configuration? | An unchanged wrong path fails again; apply the corrected configuration and recreate. |
| Does ready prove correct predictions? | No; it checks loaded dependencies. Functional inference and quality need separate checks. |
| Does unhealthy automatically stop traffic? | No; this setup exposes the failure without automatic routing or restart. |

