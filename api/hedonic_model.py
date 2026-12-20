"""
Hedonic Rent Prediction & Arbitrage Engine.
Loads the trained supervised regressor to predict intrinsic commercial fair rent,
with an automatic cross-version in-memory fit fallback if the binary artifact
cannot be unpickled on a different Python/scikit-learn runtime.
"""

import math
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List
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

FEATURE_NAMES: List[str] = [
    "lat", "lon",
    "poi_count", "shops", "transit_stops", "bus_stops", "metro_stops", "amenities",
    "restaurants", "medical", "mobile", "laptop_elec", "automobile", "stationery",
    "log_poi", "log_shops", "retail_intensity", "transit_per_shop", "metro_flag",
    "restaurant_density", "medical_density", "commercial_specialization",
    "dist_to_tnagar", "dist_to_nungambakkam", "dist_to_guindy_omr",
    "dist_to_parrys_cbd", "dist_to_airport", "min_dist_to_any_cbd",
]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine geodesic distance in km."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    a = max(0.0, min(1.0, a))
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def build_feature_row(locality_item: Dict[str, Any]) -> Optional[Dict[str, float]]:
    """Construct the 28-feature spatial vector for one locality."""
    lat = locality_item.get("actual_lat") if locality_item.get("actual_lat") is not None else locality_item.get("lat")
    lon = locality_item.get("actual_lon") if locality_item.get("actual_lon") is not None else locality_item.get("lon")
    if lat is None or lon is None:
        return None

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

    row: Dict[str, float] = {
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
    return row


class HedonicRentPredictor:
    """Predicts intrinsic fair market rent and computes commercial arbitrage."""

    def __init__(self, model_path: Optional[Path] = None):
        self.model_path = model_path or MODEL_PATH
        self.model = None
        self.feature_names = list(FEATURE_NAMES)
        self.metrics = {}
        self.algorithm = "Extra Trees Regressor"
        self.load_error: Optional[str] = None
        self._load_model()

    def _load_model(self):
        if not self.model_path.exists():
            self.load_error = f"Artifact not found at {self.model_path}"
            print(f"[HedonicModel] {self.load_error}. Will fall back to runtime fit if data provided.")
            return

        try:
            saved = joblib.load(self.model_path)
            self.model = saved.get("model")
            self.feature_names = saved.get("feature_names", list(FEATURE_NAMES))
            self.metrics = saved.get("metrics", {})
            self.algorithm = saved.get("algorithm", "Extra Trees Regressor")
            self.load_error = None
            print(f"[HedonicModel] Successfully loaded {self.algorithm} (Test R²: {self.metrics.get('test_r2', 0)*100:.1f}%)")
        except Exception as e:
            self.load_error = str(e)
            print(f"[HedonicModel] Failed to load model artifact: {e}")
            self.model = None

    def ensure_ready(self, localities_data: Optional[Dict[str, Any]]) -> bool:
        """Train ExtraTreesRegressor in memory if the precompiled pickle could not load."""
        if self.is_available:
            return True
        if not localities_data:
            return False

        try:
            from sklearn.ensemble import ExtraTreesRegressor
            from sklearn.model_selection import train_test_split
            from sklearn.metrics import r2_score, mean_absolute_error, mean_absolute_percentage_error

            rows = []
            targets = []
            for item in localities_data.get("localities", {}).values():
                rent = item.get("rent")
                rent_source = item.get("rent_source", "unknown")
                rent_conf = float(item.get("rent_confidence", 0.0) or 0.0)
                if rent is None or rent_source not in ("direct", "nearby_interpolated") or rent_conf < 0.35:
                    continue
                feat = build_feature_row(item)
                if feat is None:
                    continue
                rows.append(feat)
                targets.append(float(rent))

            if len(rows) < 50:
                self.load_error = f"Insufficient high-confidence rows ({len(rows)}) for fallback training"
                return False

            X = pd.DataFrame(rows)[FEATURE_NAMES]
            y = np.array(targets, dtype=float)
            X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.20, random_state=42)

            model = ExtraTreesRegressor(
                n_estimators=150, max_depth=10, min_samples_leaf=2, random_state=42
            )
            model.fit(X_train, y_train)
            y_pred = model.predict(X_test)

            self.model = model
            self.feature_names = list(FEATURE_NAMES)
            self.algorithm = "Extra Trees Regressor (Runtime Fit)"
            self.metrics = {
                "test_r2": float(round(r2_score(y_test, y_pred), 4)),
                "test_mae": float(round(mean_absolute_error(y_test, y_pred), 2)),
                "test_mape": float(round(mean_absolute_percentage_error(y_test, y_pred) * 100, 2)),
            }
            self.load_error = None
            print(f"[HedonicModel] Runtime fallback fit ready (Test R²: {self.metrics['test_r2']*100:.1f}%)")
            return True
        except Exception as e:
            self.load_error = f"Fallback fit failed: {e}"
            print(f"[HedonicModel] {self.load_error}")
            self.model = None
            return False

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

        row = build_feature_row(locality_item)
        if row is None:
            return None, None, "INVALID_COORDINATES"

        try:
            feat_df = pd.DataFrame([row])[self.feature_names]
            pred_rent = float(np.round(self.model.predict(feat_df)[0], 1))
        except Exception as e:
            print(f"[HedonicModel] Prediction error: {e}")
            return None, None, "ERROR"

        raw_rent = locality_item.get("rent")
        try:
            actual_rent = float(raw_rent) if raw_rent and raw_rent != "N/A" else None
        except (ValueError, TypeError):
            actual_rent = None

        if actual_rent is None or actual_rent <= 0 or pred_rent <= 0:
            return pred_rent, None, "NO_BASE_RENT"

        diff = pred_rent - actual_rent
        arbitrage_pct = round((diff / pred_rent) * 100, 1)

        if arbitrage_pct >= 10.0:
            verdict = "UNDERPRICED"
        elif arbitrage_pct <= -10.0:
            verdict = "OVERPRICED"
        else:
            verdict = "FAIR_VALUE"

        return pred_rent, arbitrage_pct, verdict


# Global singleton instance for high-throughput in-memory inference
hedonic_predictor = HedonicRentPredictor()
