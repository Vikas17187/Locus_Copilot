"""
Standalone Inference Demo for ML Spatial Hedonic Rent Regressor.
Reuses shared feature engineering and reads the canonical model under api/models/.
"""

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from api.hedonic_model import build_feature_row

MODEL_PATH = BASE_DIR / "api" / "models" / "hedonic_rent_regressor.joblib"
LOCALITIES_JSON = BASE_DIR / "api" / "localities.json"


def test_inference(locality_search: str = "T Nagar"):
    if not MODEL_PATH.exists():
        print(f"Error: Model artifact not found at {MODEL_PATH}")
        return

    saved = joblib.load(MODEL_PATH)
    model = saved["model"]
    feature_names = saved["feature_names"]
    metrics = saved["metrics"]

    print("=" * 65)
    print(f"LOADED MODEL: {saved.get('algorithm')}")
    print(f"Test R² Score: {metrics['test_r2']*100:.1f}% | MAE: ₹{metrics['test_mae']}/sq.ft")
    print("=" * 65)

    with open(LOCALITIES_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    matches = [
        (loc_id, item)
        for loc_id, item in data.get("localities", {}).items()
        if locality_search.lower() in (item.get("locality_name") or item.get("name") or "").lower()
    ]

    if not matches:
        print(f"No locality found matching '{locality_search}'")
        return

    print(f"\nFound {len(matches)} matching localities for query '{locality_search}':\n")
    print(f"{'Locality Name':<28} | {'Actual Rent':<12} | {'ML Fair Rent':<12} | {'Arbitrage Index':<18} | {'Verdict'}")
    print("-" * 85)

    for _, item in matches[:8]:
        name = item.get("locality_name") or item.get("name") or "Unknown"
        row = build_feature_row(item)
        if row is None:
            continue
        actual_rent = float(item.get("rent", 50.0))
        feat_df = pd.DataFrame([row])[feature_names]
        pred_rent = float(np.round(model.predict(feat_df)[0], 1))
        if pred_rent <= 0:
            continue

        arbitrage = ((pred_rent - actual_rent) / pred_rent) * 100
        if arbitrage >= 10.0:
            verdict = "UNDERPRICED (Alpha Bargain)"
        elif arbitrage <= -10.0:
            verdict = "OVERPRICED (Rent Premium)"
        else:
            verdict = "FAIR VALUE (Balanced)"

        print(f"{name:<28} | ₹{actual_rent:<10.1f} | ₹{pred_rent:<10.1f} | {arbitrage:+6.1f}%            | {verdict}")


if __name__ == "__main__":
    query = sys.argv[1] if len(sys.argv) > 1 else "T Nagar"
    test_inference(query)
