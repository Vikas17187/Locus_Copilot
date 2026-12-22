"""
Hedonic Rent Prediction & Arbitrage Engine.

Serves precomputed fair-rent predictions from api/ml_precomputed.json at runtime
so serverless cold starts never import pandas, scikit-learn, or joblib.
Training/model-file loading stays lazy for offline ml_lab scripts only.
"""

import json
import math
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List

MODEL_PATH = Path(__file__).resolve().parent / "models" / "hedonic_rent_regressor.joblib"
PRECOMPUTED_PATH = Path(__file__).resolve().parent / "ml_precomputed.json"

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
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    a = max(0.0, min(1.0, a))
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def build_feature_row(locality_item: Dict[str, Any]) -> Optional[Dict[str, float]]:
    """Construct the 28-feature spatial vector for one locality (pure stdlib)."""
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
        "log_poi": math.log1p(max(0.0, float(poi_count))),
        "log_shops": math.log1p(max(0.0, float(shops))),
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
    """Instant precomputed lookup with optional lazy joblib fallback for offline scripts."""

    def __init__(self, model_path: Optional[Path] = None, precomputed_path: Optional[Path] = None):
        self.model_path = model_path or MODEL_PATH
        self.precomputed_path = precomputed_path or PRECOMPUTED_PATH
        self.model = None
        self.feature_names = list(FEATURE_NAMES)
        self.metrics: Dict[str, Any] = {}
        self.honest_evaluation: Dict[str, Any] = {}
        self.algorithm = "Extra Trees Regressor"
        self.predictions: Dict[str, Dict[str, Any]] = {}
        self.load_error: Optional[str] = None
        self._load_precomputed()

    def _load_precomputed(self):
        if not self.precomputed_path.exists():
            return
        try:
            with open(self.precomputed_path, "r", encoding="utf-8") as f:
                bundle = json.load(f)
            meta = bundle.get("meta", {})
            self.predictions = bundle.get("predictions", {})
            self.algorithm = meta.get("algorithm", "Extra Trees Regressor")
            self.metrics = meta.get("metrics", {})
            self.honest_evaluation = meta.get("honest_evaluation", {})
            self.load_error = None
        except Exception as e:
            self.load_error = str(e)

    def _load_model(self):
        """Lazy offline loader used by scripts/enrich_and_precompute.py and ml_lab."""
        if not self.model_path.exists():
            self.load_error = f"Artifact not found at {self.model_path}"
            return
        try:
            import joblib
            saved = joblib.load(self.model_path)
            self.model = saved.get("model")
            self.feature_names = saved.get("feature_names", list(FEATURE_NAMES))
            self.metrics = saved.get("metrics", self.metrics)
            self.algorithm = saved.get("algorithm", self.algorithm)
            self.load_error = None
        except Exception as e:
            self.load_error = str(e)
            self.model = None

    def ensure_ready(self, localities_data: Optional[Dict[str, Any]] = None) -> bool:
        if self.predictions:
            return True
        if self.model is not None:
            return True
        self._load_model()
        return self.is_available

    @property
    def is_available(self) -> bool:
        return bool(self.predictions) or (self.model is not None)

    def predict_by_id(self, locality_id: str) -> Optional[Tuple[Optional[float], Optional[float], str]]:
        hit = self.predictions.get(locality_id)
        if hit:
            return hit.get("fair_rent"), hit.get("arbitrage_pct"), hit.get("verdict", "UNAVAILABLE")
        return None

    def predict_fair_rent(self, locality_item: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], str]:
        """Lookup precomputed fair rent first; run sklearn model only if explicitly loaded."""
        loc_id = locality_item.get("id")
        if loc_id and self.model is None and loc_id in self.predictions:
            hit = self.predictions[loc_id]
            return hit.get("fair_rent"), hit.get("arbitrage_pct"), hit.get("verdict", "UNAVAILABLE")

        if self.model is None:
            return None, None, "UNAVAILABLE"

        row = build_feature_row(locality_item)
        if row is None:
            return None, None, "INVALID_COORDINATES"

        try:
            import pandas as pd
            feat_df = pd.DataFrame([row])[self.feature_names]
            pred_rent = float(round(float(self.model.predict(feat_df)[0]), 1))
        except Exception:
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


# Global singleton (pure JSON load at import time — zero sklearn/pandas overhead)
hedonic_predictor = HedonicRentPredictor()
