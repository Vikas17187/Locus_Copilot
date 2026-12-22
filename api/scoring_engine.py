"""
Scoring Engine: Weighted multi-criteria decision algorithm.
Ranks locations based on user-selected criteria and weights.

Zero cold-start ML/pandas/sklearn overhead: looks up precomputed fair-rent
predictions from api/ml_precomputed.json and computes H3 hexagon boundaries
on demand for only the top returned zones.
"""

from pathlib import Path
from typing import Dict, List, Optional
import json
import math

try:
    import h3
except ImportError:
    h3 = None

BUSINESS_TYPES = ["medical", "restaurant", "laptop", "mobile", "automobile", "stationery"]
PRECOMPUTED_PATH = Path(__file__).resolve().parent / "ml_precomputed.json"


def load_precomputed_predictions(path: Path = PRECOMPUTED_PATH) -> Dict[str, Dict]:
    if not path.exists():
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data.get("predictions", {}) if isinstance(data, dict) else {}
    except Exception:
        return {}


class ScoringEngine:
    """Weighted multi-criteria scoring for location analysis."""

    CRITERIA = {
        "rent": {
            "name": "Affordability",
            "field": "rent_normalized",
            "description": "Lower rent = higher score",
            "default_weight": 0.25,
        },
        "crowd": {
            "name": "Footfall",
            "field": "crowd_normalized",
            "description": "More POIs/footfall = higher score",
            "default_weight": 0.25,
        },
        "competition": {
            "name": "Competition fit",
            "field": "competition_normalized",
            "description": "Matches ideal competitor density for this business type",
            "default_weight": 0.25,
        },
        "accessibility": {
            "name": "Transit access",
            "field": "accessibility_normalized",
            "description": "Closer to bus, rail, or metro stops = higher score",
            "default_weight": 0.25,
        },
    }

    BUSINESS_WEIGHT_MODIFIERS = {
        "medical": {"rent": 1.0, "crowd": 0.8, "competition": 1.35, "accessibility": 1.55},
        "restaurant": {"rent": 1.0, "crowd": 1.5, "competition": 1.35, "accessibility": 1.0},
        "laptop": {"rent": 1.0, "crowd": 1.35, "competition": 1.35, "accessibility": 1.1},
        "mobile": {"rent": 1.0, "crowd": 1.3, "competition": 1.25, "accessibility": 1.15},
        "automobile": {"rent": 1.45, "crowd": 0.75, "competition": 1.35, "accessibility": 0.95},
        "stationery": {"rent": 1.1, "crowd": 1.25, "competition": 1.25, "accessibility": 1.35},
    }

    BUSINESS_COMPETITION_MODE = {
        "medical": "balanced",
        "restaurant": "demand_following",
        "laptop": "demand_following",
        "mobile": "balanced",
        "automobile": "opportunity",
        "stationery": "opportunity",
    }

    BUSINESS_SUPPORT_PROFILES = {
        "medical": {"rent_normalized": 0.2, "crowd_normalized": 0.1, "accessibility_normalized": 0.4, "competition_normalized": 0.3},
        "restaurant": {"rent_normalized": 0.2, "crowd_normalized": 0.45, "accessibility_normalized": 0.2, "competition_normalized": 0.15},
        "laptop": {"rent_normalized": 0.25, "crowd_normalized": 0.3, "accessibility_normalized": 0.2, "competition_normalized": 0.25},
        "mobile": {"rent_normalized": 0.2, "crowd_normalized": 0.35, "accessibility_normalized": 0.25, "competition_normalized": 0.2},
        "automobile": {"rent_normalized": 0.45, "crowd_normalized": 0.05, "accessibility_normalized": 0.2, "competition_normalized": 0.3},
        "stationery": {"rent_normalized": 0.2, "crowd_normalized": 0.25, "accessibility_normalized": 0.35, "competition_normalized": 0.2},
    }

    BUSINESS_SIGNAL_MULTIPLIER = {
        "medical": 0.12,
        "restaurant": 0.16,
        "laptop": 0.14,
        "mobile": 0.12,
        "automobile": 0.15,
        "stationery": 0.13,
    }

    def __init__(self, localities_data: Dict, precomputed_predictions: Optional[Dict[str, Dict]] = None):
        self.localities = localities_data
        self.precomputed_predictions = (
            precomputed_predictions
            if precomputed_predictions is not None
            else load_precomputed_predictions()
        )

    @staticmethod
    def _haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        """Haversine distance in km between two lat/lon points."""
        r = 6371.0
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = (
            math.sin(dlat / 2) ** 2
            + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
        )
        a = max(0.0, min(1.0, a))
        return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))

    @staticmethod
    def _get_hex_boundary(locality_id: str) -> List[List[float]]:
        """Return closed polygon [[lat, lon], ...] for an H3 cell ID."""
        if not h3 or not locality_id:
            return []
        try:
            pts = h3.cell_to_boundary(locality_id)
            return [[round(float(lat), 5), round(float(lon), 5)] for lat, lon in pts]
        except Exception:
            return []

    @staticmethod
    def _build_why_summary(
        breakdown: Dict[str, float],
        locality: Dict,
        business_type: Optional[str],
        mode: str,
        arb_pct: Optional[float],
        rent_val,
    ) -> str:
        """Generate a concise plain-English explanation of why this zone ranked here."""
        labels = {
            "rent": "lower rent",
            "crowd": "strong footfall",
            "competition": (
                "open gap with fewer rivals" if mode == "opportunity"
                else "proven customer demand" if mode == "demand_following"
                else "balanced competition"
            ),
            "accessibility": "close transit access",
        }
        ranked_drivers = sorted(breakdown.items(), key=lambda kv: kv[1], reverse=True)
        top_keys = [k for k, v in ranked_drivers if v > 0][:2]

        parts = []
        if top_keys:
            joined = " and ".join(labels.get(k, k) for k in top_keys)
            parts.append(f"Ranks well for {joined}")

        poi_count = int(locality.get("poi_count") or 0)
        if poi_count > 0:
            parts.append(f"{poi_count:,} nearby places")

        near_km = locality.get("nearest_transit_km")
        near_name = (locality.get("nearest_transit_name") or "").strip()
        if near_km is not None:
            if near_km <= 2.5 and near_name and near_name.lower() not in ("bus stop", "metro stop", "rail stop"):
                parts.append(f"{near_km:.1f} km to {near_name}")
            elif near_km <= 5.0:
                parts.append(f"{near_km:.1f} km to nearest stop")
            else:
                parts.append(f"nearest transit is {near_km:.1f} km away")

        if arb_pct is not None and isinstance(rent_val, (int, float)):
            if arb_pct >= 10:
                parts.append("rent looks below similar zones")
            elif arb_pct <= -10:
                parts.append("asking rent is above similar zones")

        if not parts:
            return "Balanced mix of rent, footfall, competition fit, and transit access."
        return " · ".join(parts) + "."

    def normalize_weights(self, weights: Dict[str, float]) -> Dict[str, float]:
        total = sum(weights.values())
        if total == 0:
            return {k: 1.0 / len(weights) for k in weights}
        return {k: v / total for k, v in weights.items()}

    def compute_score(self, locality: Dict, weights: Dict[str, float], rent_field: str = "rent_normalized") -> float:
        """Compute weighted score for a locality using generic criteria."""
        score = 0.0
        for criterion, weight in weights.items():
            if criterion not in self.CRITERIA:
                continue
            field = rent_field if criterion == "rent" else self.CRITERIA[criterion]["field"]
            score += weight * locality.get(field, 0.0)
        return min(max(score, 0.0), 1.0)

    def _compute_competition_value(self, bt_signal: float, bt_strength: float, mode: str, demand_proxy: float) -> float:
        """Compute business-type-aware competition fit component."""
        if mode == "opportunity":
            target_presence = min(0.35, demand_proxy * 0.45)
        elif mode == "demand_following":
            target_presence = max(0.55, demand_proxy * 0.8)
        else:
            target_presence = 0.45

        presence_fit = max(0.0, 1.0 - abs(bt_signal - target_presence) / 0.65)

        if mode == "opportunity":
            mode_comp = 1.0 - bt_strength
        elif mode == "demand_following":
            mode_comp = bt_strength
        else:
            mode_comp = max(0.0, 1.0 - abs(bt_strength - 0.45) / 0.55)

        return min(max(0.55 * mode_comp + 0.45 * presence_fit, 0.0), 1.0)

    def rank_locations(
        self,
        reference_lat: float,
        reference_lon: float,
        search_radius_km: float,
        weights: Dict[str, float],
        limit: int = 10,
        business_type: str = None,
    ) -> List[Dict]:
        """Rank nearby localities based on criteria and business type."""
        if business_type and business_type.strip().lower() == "stationary":
            business_type = "stationery"
        elif business_type:
            business_type = business_type.strip().lower()

        weights = self.normalize_weights(weights)

        if business_type and business_type in self.BUSINESS_WEIGHT_MODIFIERS:
            mods = self.BUSINESS_WEIGHT_MODIFIERS[business_type]
            adjusted = {k: weights.get(k, 0) * mods.get(k, 1.0) for k in weights}
            weights = self.normalize_weights(adjusted)

        candidates = []
        max_bt_count = 0

        lat_offset = search_radius_km / 111.0
        cos_lat = max(0.05, abs(math.cos(math.radians(reference_lat))))
        lon_offset = search_radius_km / (111.0 * cos_lat)

        in_memory_locs = self.localities.get("localities") if self.localities else None
        if in_memory_locs:
            min_lat = reference_lat - lat_offset
            max_lat = reference_lat + lat_offset
            min_lon = reference_lon - lon_offset
            max_lon = reference_lon + lon_offset
            for locality_id, locality in in_memory_locs.items():
                lat = locality.get("lat")
                lon = locality.get("lon")
                if lat is None or lon is None:
                    continue
                if not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
                    continue

                dist_km = self._haversine(reference_lat, reference_lon, lat, lon)
                if dist_km > search_radius_km:
                    continue

                candidates.append((locality_id, locality, dist_km))
                if business_type:
                    bt_count = locality.get("business_types", {}).get(business_type, 0)
                    if bt_count > max_bt_count:
                        max_bt_count = bt_count
        else:
            try:
                from .database import get_db_connection
            except ImportError:
                from database import get_db_connection

            conn = get_db_connection()
            try:
                cursor = conn.cursor()
                cursor.execute("""
                    SELECT id, lat, lon, data
                    FROM localities
                    WHERE lat BETWEEN ? AND ?
                      AND lon BETWEEN ? AND ?
                """, (
                    reference_lat - lat_offset, reference_lat + lat_offset,
                    reference_lon - lon_offset, reference_lon + lon_offset,
                ))
                rows = cursor.fetchall()
            finally:
                conn.close()

            for row in rows:
                locality_id = row["id"]
                lat = row["lat"]
                lon = row["lon"]
                if lat is None or lon is None:
                    continue
                dist_km = self._haversine(reference_lat, reference_lon, lat, lon)
                if dist_km > search_radius_km:
                    continue
                locality = json.loads(row["data"])
                candidates.append((locality_id, locality, dist_km))
                if business_type:
                    bt_count = locality.get("business_types", {}).get(business_type, 0)
                    if bt_count > max_bt_count:
                        max_bt_count = bt_count

        # Determine rent field based on business type
        rent_field = "rent_normalized"
        rent_raw_field = "rent"
        rent_label = "Blended"
        if business_type in ["restaurant", "stationery", "laptop"]:
            rent_field = "rent_retail_normalized"
            rent_raw_field = "rent_retail"
            rent_label = "Retail"
        elif business_type in ["medical", "mobile", "automobile"]:
            rent_field = "rent_office_normalized"
            rent_raw_field = "rent_office"
            rent_label = "Commercial"
        elif business_type:
            rent_field = "rent_residential_normalized"
            rent_raw_field = "rent_residential"
            rent_label = "Residential"

        nearby = []

        for locality_id, locality, dist_km in candidates:
            lat = locality["lat"]
            lon = locality["lon"]

            if business_type in BUSINESS_TYPES:
                bt_count = locality.get("business_types", {}).get(business_type, 0)
                bt_signal = locality.get(f"{business_type}_normalized", 0.0)
                bt_strength = (bt_count / max_bt_count) if max_bt_count > 0 else 0.0
                shop_count = max(locality.get("shops", 0), 1)
                bt_share = min(1.0, bt_count / shop_count)

                crowd = locality.get("crowd_normalized", 0.0)
                access = locality.get("accessibility_normalized", 0.0)
                demand_proxy = (0.55 * crowd) + (0.45 * access)

                mode = self.BUSINESS_COMPETITION_MODE.get(business_type, "balanced")
                competition_value = self._compute_competition_value(bt_signal, bt_strength, mode, demand_proxy)

                score = 0.0
                for criterion, weight in weights.items():
                    if criterion not in self.CRITERIA:
                        continue
                    if criterion == "competition":
                        score += weight * competition_value
                    else:
                        field = rent_field if criterion == "rent" else self.CRITERIA[criterion]["field"]
                        score += weight * locality.get(field, 0.0)

                support_profile = self.BUSINESS_SUPPORT_PROFILES.get(business_type, {})
                support_score = 0.0
                for field_name, field_weight in support_profile.items():
                    support_score += locality.get(field_name, 0.0) * field_weight

                support_bonus = support_score * 0.15
                type_signal_bonus = bt_signal * self.BUSINESS_SIGNAL_MULTIPLIER.get(business_type, 0.1)

                if mode == "opportunity":
                    mode_bonus = (1.0 - bt_share) * 0.08
                    low_presence_penalty = 0.0
                elif mode == "demand_following":
                    mode_bonus = bt_share * 0.1
                    low_presence_penalty = 0.08 if bt_count == 0 else 0.0
                else:
                    mode_bonus = max(0.0, 1.0 - abs(bt_share - 0.45) / 0.55) * 0.08
                    low_presence_penalty = 0.04 if bt_count == 0 else 0.0

                rent_confidence = float(locality.get("rent_confidence", 0.5))
                confidence_factor = 0.88 + 0.12 * min(max(rent_confidence, 0.0), 1.0)

                raw_score = (score + support_bonus + type_signal_bonus + mode_bonus - low_presence_penalty) * confidence_factor
                if raw_score > 0.80:
                    score = 0.80 + 0.19 * math.tanh((raw_score - 0.80) / 0.28)
                else:
                    score = max(0.0, raw_score)
            else:
                score = self.compute_score(locality, weights, rent_field=rent_field)
                competition_value = locality.get("competition_normalized", 0)
                bt_signal = 0.0
                bt_strength = 0.0
                mode = "general"

            raw_breakdown = {
                "rent": weights.get("rent", 0) * locality.get(rent_field, 0.0),
                "crowd": weights.get("crowd", 0) * locality.get("crowd_normalized", 0),
                "competition": weights.get("competition", 0) * competition_value,
                "accessibility": weights.get("accessibility", 0) * locality.get("accessibility_normalized", 0),
            }
            bd_sum = sum(raw_breakdown.values())
            if bd_sum > 0:
                breakdown = {k: round((v / bd_sum) * score, 4) for k, v in raw_breakdown.items()}
            else:
                breakdown = {k: 0.0 for k in raw_breakdown}

            rent_src = locality.get("rent_source", "unknown")
            rent_quality = locality.get("rent_quality") or ("direct_benchmark" if rent_src == "direct" else "estimated")
            rent_val = locality.get(rent_raw_field, "N/A")

            nearby.append(
                {
                    "_raw_locality": locality,
                    "_mode": mode,
                    "id": locality_id,
                    "name": locality.get("name", "Unknown"),
                    "locality_name": locality.get("locality_name", ""),
                    "sublabel": locality.get("sublabel", ""),
                    "display_label": locality.get("display_label") or locality.get("locality_name") or locality.get("name", "Unknown"),
                    "landmark": locality.get("landmark", ""),
                    "street": locality.get("street", ""),
                    "lat": lat,
                    "lon": lon,
                    "display_lat": locality.get("actual_lat", lat),
                    "display_lon": locality.get("actual_lon", lon),
                    "score": score,
                    "score_percent": round(score * 100, 1),
                    "breakdown": breakdown,
                    "distance_km": round(dist_km, 2),
                    "hex_boundary": [],
                    "why_summary": "",
                    "ml_fair_rent": None,
                    "rent_arbitrage_pct": None,
                    "arbitrage_verdict": "UNAVAILABLE",
                    "features": {
                        "poi_count": locality.get("poi_count", 0),
                        "transit_stops": locality.get("transit_stops", 0),
                        "bus_stops": locality.get("bus_stops", 0),
                        "metro_stops": locality.get("metro_stops", 0),
                        "nearest_transit_km": locality.get("nearest_transit_km"),
                        "nearest_transit_name": locality.get("nearest_transit_name", ""),
                        "nearest_transit_type": locality.get("nearest_transit_type", "bus"),
                        "nearest_metro_km": locality.get("nearest_metro_km"),
                        "nearest_metro_name": locality.get("nearest_metro_name", ""),
                        "rent": rent_val,
                        "blended_rent": locality.get("rent"),
                        "rent_label": rent_label,
                        "rent_source": rent_src,
                        "rent_quality": rent_quality,
                        "rent_confidence": locality.get("rent_confidence", 0.0),
                        "shops": locality.get("shops", 0),
                        "amenities": locality.get("amenities", 0),
                        "business_types": locality.get("business_types", {}),
                        "business_type_signal": round(bt_signal, 3),
                        "business_type_strength": round(bt_strength, 3),
                    },
                    "constraint_details": {
                        "affordability": {
                            "label": "Affordability (Lower Rent is Better)",
                            "rent_amount": f"₹{rent_val:.0f}/sqft" if isinstance(rent_val, (int, float)) else "N/A",
                            "normalized_score": round(locality.get(rent_field, 0.0) * 100, 1),
                            "confidence": round(float(locality.get("rent_confidence", 0.0)) * 100, 1),
                            "source": rent_src,
                            "quality": rent_quality,
                        },
                        "crowd_density": {
                            "label": "Footfall (Nearby Places Activity)",
                            "poi_count": locality.get("poi_count", 0),
                            "normalized_score": round(locality.get("crowd_normalized", 0) * 100, 1),
                        },
                        "competition": {
                            "label": (
                                (
                                    f"Competition fit (Lower {business_type.title()} rivalry)"
                                    if mode == "opportunity"
                                    else f"Competition fit (Validated {business_type.title()} demand)"
                                    if mode == "demand_following"
                                    else f"Competition fit ({business_type.title()} balance)"
                                )
                                if business_type
                                else "Competition fit (General shop density)"
                            ),
                            "shop_count": locality.get("business_types", {}).get(business_type, locality.get("shops", 0)) if business_type else locality.get("shops", 0),
                            "normalized_score": round(competition_value * 100, 1),
                            "business_type_signal": round(bt_signal * 100, 1),
                        },
                        "accessibility": {
                            "label": "Transit access (Distance to nearest stop)",
                            "transit_stops": locality.get("transit_stops", 0),
                            "bus_stops": locality.get("bus_stops", 0),
                            "metro_stops": locality.get("metro_stops", 0),
                            "nearest_transit_km": locality.get("nearest_transit_km"),
                            "nearest_transit_name": locality.get("nearest_transit_name", ""),
                            "normalized_score": round(locality.get("accessibility_normalized", 0) * 100, 1),
                        },
                    },
                }
            )

        nearby.sort(key=lambda x: x["score"], reverse=True)

        unique_results = []
        seen_names = set()
        for row in nearby:
            key = (row.get("locality_name") or row.get("name") or row.get("id") or "").strip().lower()
            if key in seen_names:
                continue
            seen_names.add(key)
            unique_results.append(row)
            if len(unique_results) >= limit:
                break

        for row in unique_results:
            raw_loc = row.pop("_raw_locality", None)
            mode = row.pop("_mode", "general")
            pred = self.precomputed_predictions.get(row["id"])
            if pred:
                row["ml_fair_rent"] = pred.get("fair_rent")
                row["rent_arbitrage_pct"] = pred.get("arbitrage_pct")
                row["arbitrage_verdict"] = pred.get("verdict", "UNAVAILABLE")
            row["hex_boundary"] = self._get_hex_boundary(row["id"])
            if raw_loc is not None:
                row["why_summary"] = self._build_why_summary(
                    row["breakdown"],
                    raw_loc,
                    business_type,
                    mode,
                    row["rent_arbitrage_pct"],
                    row["features"]["rent"],
                )

        return unique_results

    def get_criterion_stats(self) -> Dict:
        """Get min/max/avg for each criterion across all localities."""
        stats = {}
        for criterion in self.CRITERIA.keys():
            field = self.CRITERIA[criterion]["field"]
            values = [locality.get(field, 0) for locality in self.localities["localities"].values()]
            values = [v for v in values if v is not None]
            if values:
                stats[criterion] = {
                    "min": min(values),
                    "max": max(values),
                    "avg": sum(values) / len(values),
                }
        return stats


def load_localities(path: Path) -> Dict:
    """Load processed localities from JSON."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)
