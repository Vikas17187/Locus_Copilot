"""
Standalone Inference Demo for ML Spatial Hedonic Rent Regressor.
Allows testing predictions and calculating commercial arbitrage for any locality.
"""

import sys
import json
from pathlib import Path
import pandas as pd
import joblib

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = BASE_DIR / "models" / "hedonic_rent_regressor.joblib"
LOCALITIES_JSON = BASE_DIR.parent / "api" / "localities.json"

def test_inference(locality_search="Velachery"):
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

    matches = []
    for loc_id, item in data.get("localities", {}).items():
        name = item.get("locality_name") or item.get("name") or ""
        if locality_search.lower() in name.lower():
            matches.append((loc_id, item))

    if not matches:
        print(f"No locality found matching '{locality_search}'")
        return

    print(f"\nFound {len(matches)} matching localities for query '{locality_search}':\n")
    print(f"{'Locality Name':<28} | {'Actual Rent':<12} | {'ML Fair Rent':<12} | {'Arbitrage Index':<18} | {'Verdict'}")
    print("-" * 85)

    from train_hedonic_rent_model import EPICENTERS, haversine_km
    import numpy as np

    for loc_id, item in matches[:8]:
        name = item.get("locality_name") or item.get("name") or "Unknown"
        lat = item.get("actual_lat") or item.get("lat")
        lon = item.get("actual_lon") or item.get("lon")
        actual_rent = float(item.get("rent", 50.0))

        bts = item.get("business_types", {})
        poi_count = item.get("poi_count", 0)
        shops = item.get("shops", 0)
        transit_stops = item.get("transit_stops", 0)
        bus_stops = item.get("bus_stops", 0)
        metro_stops = item.get("metro_stops", 0)
        amenities = item.get("amenities", 0)

        row = {
            "lat": lat,
            "lon": lon,
            "poi_count": poi_count,
            "shops": shops,
            "transit_stops": transit_stops,
            "bus_stops": bus_stops,
            "metro_stops": metro_stops,
            "amenities": amenities,
            "restaurants": bts.get("restaurant", 0),
            "medical": bts.get("medical", 0),
            "mobile": bts.get("mobile", 0),
            "laptop_elec": bts.get("laptop", 0),
            "automobile": bts.get("automobile", 0),
            "stationery": bts.get("stationery", 0),
            "log_poi": np.log1p(poi_count),
            "log_shops": np.log1p(shops),
            "retail_intensity": shops / (poi_count + 1),
            "transit_per_shop": transit_stops / (shops + 1),
            "metro_flag": 1 if metro_stops > 0 else 0,
            "restaurant_density": bts.get("restaurant", 0) / (poi_count + 1),
            "medical_density": bts.get("medical", 0) / (poi_count + 1),
            "commercial_specialization": (bts.get("restaurant", 0) + bts.get("mobile", 0) + bts.get("laptop", 0)) / (poi_count + 1),
        }

        for epic_name, (elat, elon) in EPICENTERS.items():
            row[epic_name] = haversine_km(lat, lon, elat, elon)

        row["min_dist_to_any_cbd"] = min(row[epic_name] for epic_name in EPICENTERS)

        feat_df = pd.DataFrame([row])[feature_names]
        pred_rent = float(np.round(model.predict(feat_df)[0], 1))
        diff = pred_rent - actual_rent
        arbitrage = (diff / pred_rent) * 100

        if arbitrage > 10:
            verdict = "UNDERPICED (Alpha Bargain)"
        elif arbitrage < -10:
            verdict = "OVERPRICED (Rent Premium)"
        else:
            verdict = "FAIR VALUE (Balanced)"

        print(f"{name:<28} | ₹{actual_rent:<10.1f} | ₹{pred_rent:<10.1f} | {arbitrage:+6.1f}%            | {verdict}")

if __name__ == "__main__":
    query = sys.argv[1] if len(sys.argv) > 1 else "T. Nagar"
    test_inference(query)
