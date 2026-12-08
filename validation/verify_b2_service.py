"""Check B2 service routes in-process; this does not rerun Docker health timing."""
from __future__ import annotations
import importlib.util
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT if (ROOT / "scoring/score_service.py").is_file() else ROOT / "project"
PAYLOAD = {"midprice_returns": 0.001, "spread_normalized": 0.0002,
           "order_book_imbalance": 0.1, "trade_intensity": 12}
ARTIFACT = PROJECT / "models/artifacts/model.pkl"

def load_service(name, artifact):
    os.environ["MODEL_PATH"] = str(artifact)
    spec = importlib.util.spec_from_file_location(name, PROJECT / "scoring/score_service.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        module.load_model()
    except FileNotFoundError:
        pass
    return module

def inspect(module):
    client = module.app.test_client()
    result = {}
    for key, response in [("health", client.get("/health")), ("ready", client.get("/ready")),
                          ("score", client.post("/score", json=PAYLOAD))]:
        result[key] = {"status": response.status_code, "json": response.get_json()}
    return result

if __name__ == "__main__":
    original_path = os.environ.get("MODEL_PATH")
    try:
        normal = inspect(load_service("scorer_normal", ARTIFACT))
        broken = inspect(load_service("scorer_broken", ARTIFACT.with_name("model-b2-missing.pkl")))
        recovered = inspect(load_service("scorer_recovered", ARTIFACT))
        assert [normal[k]["status"] for k in ("health", "ready", "score")] == [200, 200, 200]
        assert [broken[k]["status"] for k in ("health", "ready", "score")] == [200, 503, 503]
        assert [recovered[k]["status"] for k in ("health", "ready", "score")] == [200, 200, 200]
        assert normal["ready"]["json"]["model_loaded"] and normal["ready"]["json"]["scaler_loaded"]
        assert math.isfinite(normal["score"]["json"]["score"])
        assert normal["score"]["json"] == recovered["score"]["json"]
        historical = 6.514147292084253e-09
        report = {"method": "Flask test client; no Docker or network service started",
                  "normal": normal, "missing_model": broken, "recovered": recovered,
                  "normal_recovery_match": True,
                  "historical_canary_score": historical,
                  "uploaded_model_matches_historical_canary": math.isclose(
                      normal["score"]["json"]["score"], historical, rel_tol=1e-9, abs_tol=1e-15)}
        (ROOT / "validation/b2_service_verification.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2))
    finally:
        if original_path is None:
            os.environ.pop("MODEL_PATH", None)
        else:
            os.environ["MODEL_PATH"] = original_path
