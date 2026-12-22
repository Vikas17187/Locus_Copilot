"""
Scoring Engine: Honest, transparent weighted multi-criteria ranking.

Key fixes:
- A1: Rent is normalized relative to the candidate pool inside the active search radius
      so Affordability immediately separates cheaper vs pricier city zones instead of clipping to 0.
- A3: Pure linear weighted sum across active criteria (zero hidden additive bonuses, zero tanh compression).
      Every card's breakdown sums cleanly to its displayed fit score.
- A6: Precomputed fair-rent comparisons only attach to direct source CSV zones (never estimate vs estimate).
- A7: Zones outside transit stop coverage omit accessibility from the active denominator rather than
      inventing a fake distance or penalizing them to 0%.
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
    """Transparent weighted multi-criteria scoring for Chennai zones."""

    CRITERIA = {
        "rent": {
            "name": "Affordability",
            "field": "rent_normalized",
            "description": "Lower rent relative to nearby zones = higher score",
            "default_weight": 0.25,
        },
        "crowd": {
            "name": "Footfall",
            "field": "crowd_normalized",
            "description": "More nearby mapped places = higher score",
            "default_weight": 0.25,
        },
        "competition": {
            "name": "Competition",
            "field": "competition_normalized",
            "description": "Matches preferred competitor level for this business type",
            "default_weight": 0.25,
        },
        "accessibility": {
            "name": "Transit access",
            "field": "accessibility_normalized",
            "description": "Closer to mapped bus, rail, or metro stops = higher score",
            "default_weight": 0.25,
        },
    }

    BUSINESS_COMPETITION_MODE = {
        "medical": "balanced",
        "restaurant": "demand_following",
        "laptop": "demand_following",
        "mobile": "balanced",
        "automobile": "opportunity",
        "stationery": "opportunity",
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
        mode: str,
        rent_val,
        transit_in_cov: bool,
        price_gap_pct: Optional[float],
    ) -> str:
        labels = {
            "rent": "lower rent in this area",
            "crowd": "strong footfall",
            "competition": (
                "fewer direct rivals" if mode == "opportunity"
                else "proven customer demand" if mode == "demand_following"
                else "balanced competition"
            ),
            "accessibility": "close transit access",
        }
        top_keys = [k for k, v in sorted(breakdown.items(), key=lambda kv: kv[1], reverse=True) if v > 0][:2]
        parts = []
        if top_keys:
            parts.append("Ranks well for " + " and ".join(labels.get(k, k) for k in top_keys))

        poi_count = int(locality.get("poi_count") or 0)
        if poi_count > 0:
            parts.append(f"{poi_count:,} mapped places")

        if transit_in_cov:
            near_km = locality.get("nearest_transit_km")
            near_name = (locality.get("nearest_transit_name") or "").strip()
            if near_km is not None:
                if near_name and near_name.lower() not in ("bus stop", "metro stop", "rail stop"):
                    parts.append(f"{near_km:.1f} km to {near_name}")
                else:
                    parts.append(f"{near_km:.1f} km to nearest stop")
        else:
            parts.append("transit stops not mapped here")

        if price_gap_pct is not None and isinstance(rent_val, (int, float)):
            if price_gap_pct >= 10:
                parts.append("below model estimate")
            elif price_gap_pct <= -10:
                parts.append("above model estimate")

        return (" · ".join(parts) + ".") if parts else "Balanced score across active criteria."

    def normalize_weights(self, weights: Dict[str, float]) -> Dict[str, float]:
        clean = {k: max(0.0, float(v)) for k, v in weights.items() if k in self.CRITERIA}
        total = sum(clean.values())
        if total <= 0:
            return {k: 0.25 for k in self.CRITERIA}
        return {k: clean.get(k, 0.0) / total for k in self.CRITERIA}

    def _compute_competition_value(self, bt_signal: float, bt_strength: float, mode: str, demand_proxy: float) -> float:
        if mode == "opportunity":
            target_presence = min(0.35, demand_proxy * 0.45)
            mode_comp = 1.0 - bt_strength
        elif mode == "demand_following":
            target_presence = max(0.55, demand_proxy * 0.8)
            mode_comp = bt_strength
        else:
            target_presence = 0.45
            mode_comp = max(0.0, 1.0 - abs(bt_strength - 0.45) / 0.55)
        presence_fit = max(0.0, 1.0 - abs(bt_signal - target_presence) / 0.65)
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
        if business_type and business_type.strip().lower() == "stationary":
            business_type = "stationery"
        elif business_type:
            business_type = business_type.strip().lower()

        user_weights = self.normalize_weights(weights)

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

        if not candidates:
            return []

        # A1: Compute rent score RELATIVE to the candidate pool in the active radius!
        valid_rents = sorted(
            float(loc["rent"])
            for _, loc, _ in candidates
            if isinstance(loc.get("rent"), (int, float)) and math.isfinite(loc["rent"]) and loc["rent"] > 0
        )
        local_r_min = valid_rents[0] if valid_rents else 0.0
        local_r_max = valid_rents[-1] if valid_rents else 0.0
        rent_span = local_r_max - local_r_min

        nearby = []
        mode = self.BUSINESS_COMPETITION_MODE.get(business_type, "balanced") if business_type in BUSINESS_TYPES else "general"

        for locality_id, locality, dist_km in candidates:
            lat = locality["lat"]
            lon = locality["lon"]
            rent_val = locality.get("rent")

            if isinstance(rent_val, (int, float)) and math.isfinite(rent_val) and rent_span > 0.01:
                local_rent_score = max(0.0, min(1.0, 1.0 - (float(rent_val) - local_r_min) / rent_span))
            elif isinstance(rent_val, (int, float)):
                local_rent_score = 0.5
            else:
                local_rent_score = 0.0

            crowd_val = max(0.0, min(1.0, float(locality.get("crowd_normalized") or 0.0)))

            transit_in_cov = bool(locality.get("transit_in_coverage", locality.get("accessibility_normalized") is not None))
            acc_raw = locality.get("accessibility_normalized")
            has_acc = transit_in_cov and isinstance(acc_raw, (int, float)) and math.isfinite(acc_raw)
            access_val = max(0.0, min(1.0, float(acc_raw))) if has_acc else 0.0

            if business_type in BUSINESS_TYPES:
                bt_count = locality.get("business_types", {}).get(business_type, 0)
                bt_signal = float(locality.get(f"{business_type}_normalized", 0.0) or 0.0)
                bt_strength = (bt_count / max_bt_count) if max_bt_count > 0 else 0.0
                demand_proxy = (0.6 * crowd_val + 0.4 * access_val) if has_acc else crowd_val
                competition_val = self._compute_competition_value(bt_signal, bt_strength, mode, demand_proxy)
            else:
                bt_signal = 0.0
                bt_strength = 0.0
                competition_val = max(0.0, min(1.0, float(locality.get("competition_normalized") or 0.0)))

            # A3 & A7: Pure honest linear weighted average (renormalize only if transit is unmapped here)
            active_weights = dict(user_weights)
            if not has_acc:
                active_weights["accessibility"] = 0.0
            w_total = sum(active_weights.values())
            if w_total > 0:
                eff_weights = {k: v / w_total for k, v in active_weights.items()}
            else:
                eff_weights = {"rent": 1 / 3, "crowd": 1 / 3, "competition": 1 / 3, "accessibility": 0.0}

            breakdown = {
                "rent": round(eff_weights["rent"] * local_rent_score, 4),
                "crowd": round(eff_weights["crowd"] * crowd_val, 4),
                "competition": round(eff_weights["competition"] * competition_val, 4),
                "accessibility": round(eff_weights["accessibility"] * access_val, 4),
            }
            score = max(0.0, min(1.0, sum(breakdown.values())))

            rent_src = locality.get("rent_source", "unknown")
            rent_quality = locality.get("rent_quality") or ("source_csv" if rent_src == "direct" else "estimated")
            rent_label = "CSV estimate" if rent_quality == "source_csv" else "Estimated"

            nearby.append(
                {
                    "_raw_locality": locality,
                    "_transit_in_cov": has_acc,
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
                    "arbitrage_verdict": "ESTIMATED_ONLY",
                    "features": {
                        "poi_count": locality.get("poi_count", 0),
                        "transit_stops": locality.get("transit_stops", 0),
                        "bus_stops": locality.get("bus_stops", 0),
                        "metro_stops": locality.get("metro_stops", 0),
                        "transit_in_coverage": has_acc,
                        "nearest_transit_km": locality.get("nearest_transit_km"),
                        "nearest_transit_name": locality.get("nearest_transit_name", ""),
                        "nearest_transit_type": locality.get("nearest_transit_type", ""),
                        "nearest_metro_km": locality.get("nearest_metro_km"),
                        "nearest_metro_name": locality.get("nearest_metro_name", ""),
                        "nearest_rail_km": locality.get("nearest_rail_km"),
                        "nearest_rail_name": locality.get("nearest_rail_name", ""),
                        "rent": rent_val if rent_val is not None else "N/A",
                        "blended_rent": rent_val,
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
                            "label": "Affordability (Relative to search radius)",
                            "rent_amount": f"₹{rent_val:.0f}/sqft" if isinstance(rent_val, (int, float)) else "N/A",
                            "normalized_score": round(local_rent_score * 100, 1),
                            "confidence": round(float(locality.get("rent_confidence", 0.0)) * 100, 1),
                            "source": rent_src,
                            "quality": rent_quality,
                        },
                        "crowd_density": {
                            "label": "Footfall (Nearby mapped places)",
                            "poi_count": locality.get("poi_count", 0),
                            "normalized_score": round(crowd_val * 100, 1),
                        },
                        "competition": {
                            "label": f"Competition ({mode.replace('_', ' ')})",
                            "shop_count": locality.get("business_types", {}).get(business_type, locality.get("shops", 0)) if business_type else locality.get("shops", 0),
                            "normalized_score": round(competition_val * 100, 1),
                            "business_type_signal": round(bt_signal * 100, 1),
                        },
                        "accessibility": {
                            "label": "Transit access (Mapped stops only)",
                            "in_coverage": has_acc,
                            "transit_stops": locality.get("transit_stops", 0),
                            "nearest_transit_km": locality.get("nearest_transit_km"),
                            "nearest_transit_name": locality.get("nearest_transit_name", ""),
                            "normalized_score": round(access_val * 100, 1) if has_acc else None,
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
            has_acc = row.pop("_transit_in_cov", False)
            # A6: Attach model fair-rent comparison ONLY on direct source CSV zones!
            if raw_loc and raw_loc.get("rent_source") == "direct":
                pred = self.precomputed_predictions.get(row["id"])
                if pred:
                    row["ml_fair_rent"] = pred.get("fair_rent")
                    row["rent_arbitrage_pct"] = pred.get("arbitrage_pct")
                    row["arbitrage_verdict"] = pred.get("verdict", "ESTIMATED_ONLY")
            row["hex_boundary"] = self._get_hex_boundary(row["id"])
            if raw_loc is not None:
                row["why_summary"] = self._build_why_summary(
                    row["breakdown"],
                    raw_loc,
                    mode,
                    row["features"]["rent"],
                    has_acc,
                    row["rent_arbitrage_pct"],
                )

        return unique_results

    def get_criterion_stats(self) -> Dict:
        stats = {}
        for criterion in self.CRITERIA.keys():
            field = self.CRITERIA[criterion]["field"]
            values = [
                locality.get(field)
                for locality in self.localities["localities"].values()
                if isinstance(locality.get(field), (int, float))
            ]
            if values:
                stats[criterion] = {
                    "min": min(values),
                    "max": max(values),
                    "avg": sum(values) / len(values),
                }
        return stats


def load_localities(path: Path) -> Dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)
