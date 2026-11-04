"""
Hedonic Rent Prediction & Arbitrage Engine.
Loads the trained supervised HistGradientBoosting regressor to predict intrinsic commercial fair rent.
"""

import math
from pathlib import Path
from typing import Dict, Any, Optional, Tuple
import numpy as np
import pandas as pd
import joblib

MODEL_PATH = Path(__file__).resolve().parent / "models" / "hedonic_rent_regressor.joblib"

EPICENTERS = {
    "dist_to_tnagar": (13.0418, 80.2341),
    "dist_to_nungambakkam": (13.0600, 80.2450),
    "dist_to_guindy_omr": (13.0067, 80.2206),
    "dist_to_parrys_cbd": (13.0930, 80.2830),
    "dist_to_airport": (12.9830, 80.1690),
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine geodesic distance in km."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


class HedonicRentPredictor:
    """Predicts intrinsic fair market rent and computes commercial arbitrage."""

    def __init__(self, model_path: Optional[Path] = None):
        self.model_path = model_path or MODEL_PATH
        self.model = None
        self.feature_names = []
        self.metrics = {}
        self.algorithm = "HistGradientBoosting"
        self._load_model()

    def _load_model(self):
        if not self.model_path.exists():
            print(f"[HedonicModel] Artifact not found at {self.model_path}. Predictions will be bypassed.")
            return

        try:
            saved = joblib.load(self.model_path)
            self.model = saved.get("model")
            self.feature_names = saved.get("feature_names", [])
            self.metrics = saved.get("metrics", {})
            self.algorithm = saved.get("algorithm", "HistGradientBoosting")
            print(f"[HedonicModel] Successfully loaded {self.algorithm} (Test R²: {self.metrics.get('test_r2', 0)*100:.1f}%)")
        except Exception as e:
            print(f"[HedonicModel] Failed to load model artifact: {e}")
            self.model = None

    @property
    def is_available(self) -> bool:
        return self.model is not None

    def predict_fair_rent(self, locality_item: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], str]:
        """
        Calculates predicted fair rent, arbitrage percentage, and verdict.
        Returns: (ml_fair_rent, arbitrage_pct, arbitrage_verdict)
        """
        if not self.is_available:
            return None, None, "UNAVAILABLE"

        lat = locality_item.get("actual_lat") or locality_item.get("lat")
        lon = locality_item.get("actual_lon") or locality_item.get("lon")

        if lat is None or lon is None:
            return None, None, "INVALID_COORDINATES"

        poi_count = locality_item.get("poi_count", 0)
        shops = locality_item.get("shops", 0)
        transit_stops = locality_item.get("transit_stops", 0)
        bus_stops = locality_item.get("bus_stops", 0)
        metro_stops = locality_item.get("metro_stops", 0)
        amenities = locality_item.get("amenities", 0)

        bts = locality_item.get("business_types", {})
        restaurants = bts.get("restaurant", 0)
        medical = bts.get("medical", 0)
        mobile = bts.get("mobile", 0)
        laptop_elec = bts.get("laptop", 0)
        auto = bts.get("automobile", 0)
        stationery = bts.get("stationery", 0)

        row = {
            "lat": float(lat),
            "lon": float(lon),
            "poi_count": poi_count,
            "shops": shops,
            "transit_stops": transit_stops,
            "bus_stops": bus_stops,
            "metro_stops": metro_stops,
            "amenities": amenities,
            "restaurants": restaurants,
            "medical": medical,
            "mobile": mobile,
            "laptop_elec": laptop_elec,
            "automobile": auto,
            "stationery": stationery,
            "log_poi": float(np.log1p(poi_count)),
            "log_shops": float(np.log1p(shops)),
            "retail_intensity": float(shops / (poi_count + 1)),
            "transit_per_shop": float(transit_stops / (shops + 1)),
            "metro_flag": 1 if metro_stops > 0 else 0,
            "restaurant_density": float(restaurants / (poi_count + 1)),
            "medical_density": float(medical / (poi_count + 1)),
            "commercial_specialization": float((restaurants + mobile + laptop_elec) / (poi_count + 1)),
        }

        for epic_name, (elat, elon) in EPICENTERS.items():
            row[epic_name] = haversine_km(lat, lon, elat, elon)

        row["min_dist_to_any_cbd"] = min(row[epic_name] for epic_name in EPICENTERS)

        try:
            feat_df = pd.DataFrame([row])[self.feature_names]
            pred_rent = float(np.round(self.model.predict(feat_df)[0], 1))
        except Exception as e:
            print(f"[HedonicModel] Prediction error: {e}")
            return None, None, "ERROR"

        # Determine actual rent
        raw_rent = locality_item.get("rent")
        try:
            actual_rent = float(raw_rent) if raw_rent and raw_rent != "N/A" else None
        except (ValueError, TypeError):
            actual_rent = None

        if actual_rent is None or actual_rent <= 0:
            return pred_rent, None, "NO_BASE_RENT"

        # Arbitrage Index = (Predicted Fair Rent - Actual Rent) / Predicted Fair Rent * 100
        diff = pred_rent - actual_rent
        arbitrage_pct = round((diff / pred_rent) * 100, 1)

        if arbitrage_pct >= 10.0:
            verdict = "UNDERPICED"  # High Commercial Alpha / Bargain
        elif arbitrage_pct <= -10.0:
            verdict = "OVERPRICED"  # Rent Premium Bubble
        else:
            verdict = "FAIR_VALUE"

        return pred_rent, arbitrage_pct, verdict


# Global singleton instance for high-throughput in-memory inference
hedonic_predictor = HedonicRentPredictor()
