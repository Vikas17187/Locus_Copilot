"""
ML Engine: Machine Learning features for Locus Copilot.

Features:
1. Location Clustering  — K-Means clustering of localities into zone profiles
2. Smart Weights        — ML-recommended weights per business type
3. Personalized Recs    — Content-based recommendations from user history
"""

import json
import math
from typing import Dict, List, Optional

try:
    import numpy as np
except ImportError:
    np = None

# Optional: sklearn imported lazily only when training (not when serving precomputed JSON)
SKLEARN_AVAILABLE = False


# ============================================================================
# 1. LOCATION CLUSTERING
# ============================================================================

# Cluster profile labels (assigned after analyzing centroids)
CLUSTER_PROFILES = {
    0: {"name": "Commercial hub", "icon": "commercial", "color": "#2DD4BF",
        "description": "Highest footfall, dense retail footprint, established customer catchment"},
    1: {"name": "Residential zone", "icon": "residential", "color": "#60A5FA",
        "description": "Moderate retail density, steadier neighborhood rent, local loyalty"},
    2: {"name": "Transit corridor", "icon": "transit", "color": "#A78BFA",
        "description": "Strong bus, rail, or metro connectivity with high commuter flow"},
    3: {"name": "Outer / low data", "icon": "emerging", "color": "#F5B544",
        "description": "Sparse mapped retail and transit — verify demand on site"},
    4: {"name": "Premium district", "icon": "premium", "color": "#F472B6",
        "description": "High commercial rents and established destination retail"},
}


class LocationClusterer:
    """Groups localities into meaningful zones using K-Means."""

    def __init__(self, n_clusters: int = 5):
        self.n_clusters = n_clusters
        self.model = None
        self.scaler = None
        self.cluster_labels = {}  # locality_id -> cluster_id
        self.cluster_profiles = {}  # cluster_id -> profile info
        self.feature_names = [
            "poi_count", "shops", "transit_stops",
            "rent_normalized", "crowd_normalized",
            "accessibility_normalized", "competition_normalized"
        ]
        self.is_trained = False

    def train(self, localities_data: Dict) -> Dict:
        """
        Train K-Means on locality features.

        Args:
            localities_data: The full localities dict from localities.json

        Returns:
            Dict with cluster assignments and profiles
        """
        try:
            from sklearn.cluster import KMeans
            from sklearn.preprocessing import StandardScaler
            import numpy as _np
        except ImportError:
            return self._fallback_clustering(localities_data)

        localities = localities_data.get("localities", {})
        if not localities:
            return {"error": "No locality data available"}

        # Separate unmapped/empty outer zones explicitly so they never pollute urban/transit clusters
        urban_ids = []
        urban_features = []
        empty_ids = []

        for loc_id, loc in localities.items():
            poi_cnt = float(loc.get("poi_count") or 0)
            shops_cnt = float(loc.get("shops") or 0)
            t_cnt = float(loc.get("transit_stops") or 0)
            if poi_cnt < 5 and shops_cnt == 0 and t_cnt == 0:
                empty_ids.append(loc_id)
                continue
            acc_raw = loc.get("accessibility_normalized")
            acc_val = float(acc_raw) if isinstance(acc_raw, (int, float)) and math.isfinite(acc_raw) else 0.0
            rent_val = float(loc.get("rent") or 0.0)
            urban_features.append([
                math.log1p(max(0.0, poi_cnt)),
                math.log1p(max(0.0, shops_cnt)),
                math.log1p(max(0.0, t_cnt)),
                rent_val,
                acc_val,
            ])
            urban_ids.append(loc_id)

        self.cluster_labels = {lid: 3 for lid in empty_ids}
        self.cluster_profiles = {k: dict(v) for k, v in CLUSTER_PROFILES.items()}

        if len(urban_features) < 8:
            return self._fallback_clustering(localities_data)

        X = _np.array(urban_features, dtype=float)
        self.scaler = StandardScaler()
        X_scaled = self.scaler.fit_transform(X)

        n_urban = min(4, len(X_scaled))
        self.model = KMeans(n_clusters=n_urban, random_state=42, n_init=20)
        labels = self.model.fit_predict(X_scaled)

        # Greedy priority assignment so the busiest retail cluster is ALWAYS "Commercial hub"
        centroids_z = _np.array([X_scaled[labels == c].mean(axis=0) for c in range(n_urban)])
        remaining = list(range(n_urban))
        remap = {}
        # 1. Commercial hub = highest mapped shops + POIs
        if remaining:
            best_comm = max(remaining, key=lambda c: centroids_z[c, 0] + centroids_z[c, 1])
            remap[best_comm] = 0
            remaining.remove(best_comm)
        # 2. Premium district = highest average rent among remaining
        if remaining:
            best_prem = max(remaining, key=lambda c: centroids_z[c, 3])
            remap[best_prem] = 4
            remaining.remove(best_prem)
        # 3. Transit corridor = highest transit stops + accessibility among remaining
        if remaining:
            best_tr = max(remaining, key=lambda c: centroids_z[c, 2] + centroids_z[c, 4])
            remap[best_tr] = 2
            remaining.remove(best_tr)
        # 4. Residential zone = remainder
        for c in remaining:
            remap[c] = 1
        for lid, c in zip(urban_ids, labels):
            self.cluster_labels[lid] = int(remap[int(c)])

        self.is_trained = True
        return self.get_cluster_summary(localities_data)

    def _assign_profiles(self, X, labels, n_clusters: int):
        """Analyze cluster centroids and assign descriptive profiles."""
        import numpy as _np
        centroids_raw = []
        for c in range(n_clusters):
            mask = labels == c
            if mask.sum() > 0:
                centroid = X[mask].mean(axis=0)
            else:
                centroid = _np.zeros(len(self.feature_names))
            centroids_raw.append(centroid)

        centroids = _np.array(centroids_raw)

        # Feature indices
        idx = {name: i for i, name in enumerate(self.feature_names)}

        # Score each cluster on different traits
        scores = {}
        for c in range(n_clusters):
            scores[c] = {
                "commercial": centroids[c][idx["shops"]] + centroids[c][idx["poi_count"]] * 0.5,
                "transit": centroids[c][idx["transit_stops"]] + centroids[c][idx["accessibility_normalized"]] * 50,
                "affordable": centroids[c][idx["rent_normalized"]] * 100,
                "crowd": centroids[c][idx["crowd_normalized"]] * 100,
                "premium": (1 - centroids[c][idx["rent_normalized"]]) * 100 + centroids[c][idx["poi_count"]] * 0.3,
            }

        # Assign profiles based on dominant trait
        used_profiles = set()
        profile_keys = ["Commercial hub", "Residential zone", "Transit corridor", "Emerging area", "Premium district"]
        profile_map = {
            "Commercial hub": "commercial",
            "Transit corridor": "transit",
            "Residential zone": "affordable",
            "Emerging area": "crowd",
            "Premium district": "premium",
        }

        # Sort clusters by their highest-scoring trait
        assignments = []
        for c in range(n_clusters):
            best_trait = None
            best_score = -1
            for profile_name, trait_key in profile_map.items():
                if profile_name not in used_profiles and scores[c][trait_key] > best_score:
                    best_score = scores[c][trait_key]
                    best_trait = profile_name
            if best_trait:
                used_profiles.add(best_trait)
                assignments.append((c, best_trait))
            else:
                # Fallback
                remaining = [p for p in profile_keys if p not in used_profiles]
                if remaining:
                    used_profiles.add(remaining[0])
                    assignments.append((c, remaining[0]))

        # Build profiles
        base_profiles = {v["name"]: (k, v) for k, v in CLUSTER_PROFILES.items()}
        self.cluster_profiles = {}
        for cluster_id, profile_name in assignments:
            if profile_name in base_profiles:
                _, profile = base_profiles[profile_name]
                self.cluster_profiles[cluster_id] = {
                    "name": profile["name"],
                    "icon": profile["icon"],
                    "color": profile["color"],
                    "description": profile["description"],
                }
            else:
                self.cluster_profiles[cluster_id] = {
                    "name": f"Zone {cluster_id}",
                    "icon": "zone",
                    "color": "#95a5a6",
                    "description": "Mixed-use area",
                }

    def _fallback_clustering(self, localities_data: Dict) -> Dict:
        """Simple rule-based clustering when sklearn is not available."""
        localities = localities_data.get("localities", {})

        for loc_id, loc in localities.items():
            crowd = loc.get("crowd_normalized", 0)
            rent = loc.get("rent_normalized", 0)
            access = loc.get("accessibility_normalized", 0)
            shops = loc.get("shops", 0)

            if shops > 5 and crowd > 0.6:
                cluster = 0  # Commercial Hub
            elif rent > 0.7 and crowd < 0.3:
                cluster = 1  # Residential
            elif access > 0.6:
                cluster = 2  # Transit Corridor
            elif crowd < 0.3 and shops < 3:
                cluster = 3  # Emerging
            else:
                cluster = 4  # Premium

            self.cluster_labels[loc_id] = cluster

        self.cluster_profiles = {k: dict(v) for k, v in CLUSTER_PROFILES.items()}
        self.is_trained = True

        return self.get_cluster_summary(localities_data)

    def get_cluster_summary(self, localities_data: Dict) -> Dict:
        """Get summary of all clusters with counts and stats."""
        localities = localities_data.get("localities", {})
        summary = {}

        for cluster_id, profile in self.cluster_profiles.items():
            members = [
                loc_id for loc_id, c in self.cluster_labels.items()
                if c == cluster_id
            ]

            # Compute averages for members (handling nullable accessibility outside transit coverage)
            avg_stats = {"rent": 0.0, "crowd": 0.0, "access": 0.0, "competition": 0.0, "count": len(members)}
            if members:
                acc_vals = []
                for loc_id in members:
                    loc = localities.get(loc_id, {})
                    avg_stats["rent"] += float(loc.get("rent_normalized") or 0.0)
                    avg_stats["crowd"] += float(loc.get("crowd_normalized") or 0.0)
                    a = loc.get("accessibility_normalized")
                    if isinstance(a, (int, float)) and math.isfinite(a):
                        acc_vals.append(float(a))
                    avg_stats["competition"] += float(loc.get("competition_normalized") or 0.0)

                n = len(members)
                avg_stats["rent"] = round(avg_stats["rent"] / n, 3)
                avg_stats["crowd"] = round(avg_stats["crowd"] / n, 3)
                avg_stats["access"] = round(sum(acc_vals) / len(acc_vals), 3) if acc_vals else 0.0
                avg_stats["competition"] = round(avg_stats["competition"] / n, 3)

            summary[cluster_id] = {
                **profile,
                "locality_count": len(members),
                "avg_scores": avg_stats,
            }

        return summary

    def get_locality_cluster(self, locality_id: str) -> Optional[Dict]:
        """Get cluster info for a specific locality."""
        if not self.is_trained:
            return None
        cluster_id = self.cluster_labels.get(locality_id)
        if cluster_id is None:
            return None
        return {
            "cluster_id": cluster_id,
            **self.cluster_profiles.get(cluster_id, {}),
        }

    def get_all_with_clusters(self, localities_data: Dict) -> List[Dict]:
        """Get all localities with their cluster assignments (for map overlay)."""
        if not self.is_trained:
            return []

        localities = localities_data.get("localities", {})
        result = []

        for loc_id, loc in localities.items():
            cluster_id = self.cluster_labels.get(loc_id)
            profile = self.cluster_profiles.get(cluster_id, {})
            result.append({
                "id": loc_id,
                "lat": loc.get("lat"),
                "lon": loc.get("lon"),
                "name": loc.get("name", ""),
                "locality_name": loc.get("locality_name", ""),
                "cluster_id": cluster_id,
                "cluster_name": profile.get("name", "Unknown"),
                "cluster_color": profile.get("color", "#95a5a6"),
                "cluster_icon": profile.get("icon", "zone"),
            })

        return result


# ============================================================================
# 2. SMART WEIGHT RECOMMENDATION
# ============================================================================

class SmartWeightRecommender:
    """
    Recommends optimal criterion weights per business type.

    Analyzes correlation between business type POI density and
    the 4 criteria scores across all localities to find patterns.
    """

    def __init__(self):
        self.recommendations = {}  # business_type -> weights
        self.is_trained = False

    def train(self, localities_data: Dict) -> Dict:
        """
        Learn weight recommendations from locality data.

        For each business type, find which criteria correlate most
        with high POI counts of that type.
        """
        localities = localities_data.get("localities", {})
        if not localities:
            return {"error": "No data"}

        # Domain-grounded commercial priorities per format, lightly nudged by observed local POI variance
        base_profiles = {
            "restaurant": {"rent": 0.20, "crowd": 0.40, "competition": 0.15, "accessibility": 0.25},
            "medical":    {"rent": 0.18, "crowd": 0.17, "competition": 0.25, "accessibility": 0.40},
            "laptop":     {"rent": 0.25, "crowd": 0.28, "competition": 0.25, "accessibility": 0.22},
            "mobile":     {"rent": 0.20, "crowd": 0.35, "competition": 0.18, "accessibility": 0.27},
            "automobile": {"rent": 0.42, "crowd": 0.10, "competition": 0.28, "accessibility": 0.20},
            "stationery": {"rent": 0.26, "crowd": 0.24, "competition": 0.16, "accessibility": 0.34},
        }
        criteria_fields = {
            "rent": "rent_normalized",
            "crowd": "crowd_normalized",
            "competition": "competition_normalized",
            "accessibility": "accessibility_normalized",
        }

        import numpy as _np
        active_locs = [l for l in localities.values() if (l.get("poi_count") or 0) > 0]
        for btype, base in base_profiles.items():
            poi_arr = _np.array([float((l.get("business_types") or {}).get(btype, 0)) for l in active_locs], dtype=float)
            blended = {}
            for key, field in criteria_fields.items():
                base_w = base[key]
                if poi_arr.size < 10 or poi_arr.std() == 0:
                    blended[key] = base_w
                    continue
                vals = []
                keep_poi = []
                for idx_l, loc in enumerate(active_locs):
                    v = loc.get(field)
                    if isinstance(v, (int, float)) and math.isfinite(v):
                        vals.append(float(v))
                        keep_poi.append(poi_arr[idx_l])
                if len(vals) < 10:
                    blended[key] = base_w
                    continue
                c_arr = _np.array(vals, dtype=float)
                p_arr = _np.array(keep_poi, dtype=float)
                if c_arr.std() == 0 or p_arr.std() == 0:
                    blended[key] = base_w
                    continue
                corr = float(_np.corrcoef(p_arr, c_arr)[0, 1])
                if not math.isfinite(corr):
                    corr = 0.0
                # Lightly nudge (±0.04 max) so business-specific economics remain distinct and meaningful
                nudge = max(-0.04, min(0.04, corr * 0.06))
                blended[key] = max(0.08, base_w + nudge)

            total = sum(blended.values())
            weights = {k: round(v / total, 2) for k, v in blended.items()}
            diff = round(1.0 - sum(weights.values()), 2)
            max_key = max(weights, key=weights.get)
            weights[max_key] = round(weights[max_key] + diff, 2)
            self.recommendations[btype] = weights

        self.is_trained = True
        return self.get_all_recommendations()

    def get_recommendation(self, business_type: str) -> Optional[Dict]:
        """Get recommended weights for a business type."""
        if not self.is_trained:
            return None

        weights = self.recommendations.get(business_type)
        if not weights:
            return None

        # Add human-readable explanation
        sorted_criteria = sorted(weights.items(), key=lambda x: x[1], reverse=True)
        top = sorted_criteria[0]
        explanation = f"For {business_type} businesses, {top[0]} is the most impactful factor ({int(top[1]*100)}% weight)."

        return {
            "business_type": business_type,
            "recommended_weights": weights,
            "explanation": explanation,
            "confidence": "high" if any(v != 0.25 for v in weights.values()) else "medium",
        }

    def get_all_recommendations(self) -> Dict:
        """Get all recommendation summaries."""
        result = {}
        for btype, weights in self.recommendations.items():
            sorted_c = sorted(weights.items(), key=lambda x: x[1], reverse=True)
            top = sorted_c[0]
            result[btype] = {
                "weights": weights,
                "top_factor": top[0],
                "top_weight": top[1],
                "explanation": f"Best results when {top[0]} weighted at {int(top[1]*100)}%",
            }
        return result


# ============================================================================
# 3. PERSONALIZED RECOMMENDATIONS
# ============================================================================

class PersonalizedRecommender:
    """
    Content-based recommendations from user search history and favorites.

    Analyzes a user's past searches (locations, weights, business types)
    to suggest new locations they might like.
    """

    def __init__(self):
        pass

    def recommend_from_history(
        self,
        user_searches: List[Dict],
        user_favorites: List[Dict],
        localities_data: Dict,
        limit: int = 5,
    ) -> List[Dict]:
        """
        Generate recommendations based on user's past behavior.

        Strategy:
        1. Build a user preference profile from search weights + favorite locations
        2. Score all localities against this profile
        3. Filter out already-visited localities
        4. Return top unvisited matches
        """
        localities = localities_data.get("localities", {})
        if not localities:
            return []

        # Step 1: Build user preference profile
        profile = self._build_user_profile(user_searches, user_favorites, localities)

        if not profile:
            return []

        # Step 2: Score all localities
        scored = []
        visited_coords = set()

        # Track visited locations
        for s in user_searches:
            lat = s.get("lat") or s.get("latitude")
            lon = s.get("lon") or s.get("longitude")
            if lat and lon:
                visited_coords.add((round(float(lat), 3), round(float(lon), 3)))

        for f in user_favorites:
            lat = f.get("lat") or f.get("latitude")
            lon = f.get("lon") or f.get("longitude")
            if lat and lon:
                visited_coords.add((round(float(lat), 3), round(float(lon), 3)))

        for loc_id, loc in localities.items():
            lat = loc.get("lat")
            lon = loc.get("lon")

            if not lat or not lon:
                continue

            # Skip visited
            coord_key = (round(float(lat), 3), round(float(lon), 3))
            if coord_key in visited_coords:
                continue

            # Compute similarity to user profile
            score = self._compute_similarity(loc, profile)

            scored.append({
                "id": loc_id,
                "name": loc.get("name", ""),
                "locality_name": loc.get("locality_name", ""),
                "lat": lat,
                "lon": lon,
                "match_score": round(score * 100, 1),
                "reason": self._generate_reason(loc, profile),
                "features": {
                    "poi_count": loc.get("poi_count", 0),
                    "transit_stops": loc.get("transit_stops", 0),
                    "rent": loc.get("rent", "N/A"),
                    "shops": loc.get("shops", 0),
                },
            })

        # Sort by match score
        scored.sort(key=lambda x: x["match_score"], reverse=True)

        return scored[:limit]

    def _build_user_profile(
        self,
        searches: List[Dict],
        favorites: List[Dict],
        localities: Dict,
    ) -> Optional[Dict]:
        """Build a user preference vector from their history."""

        if not searches and not favorites:
            return None

        # Average weights from searches
        weight_sums = {"rent": 0, "crowd": 0, "competition": 0, "accessibility": 0}
        weight_count = 0

        for s in searches:
            weights = s.get("weights", {})
            if isinstance(weights, str):
                try:
                    weights = json.loads(weights)
                except (json.JSONDecodeError, TypeError):
                    continue

            if isinstance(weights, dict) and weights:
                for k in weight_sums:
                    try:
                        wval = float(weights.get(k, 0.25))
                        weight_sums[k] += wval if (math.isfinite(wval) and wval >= 0) else 0.25
                    except (ValueError, TypeError):
                        weight_sums[k] += 0.25
                weight_count += 1

        if weight_count > 0:
            raw_avg = {k: v / weight_count for k, v in weight_sums.items()}
            avg_total = sum(raw_avg.values())
            avg_weights = {k: v / avg_total for k, v in raw_avg.items()} if avg_total > 0 else {"rent": 0.25, "crowd": 0.25, "competition": 0.25, "accessibility": 0.25}
        else:
            avg_weights = {"rent": 0.25, "crowd": 0.25, "competition": 0.25, "accessibility": 0.25}

        # Preferred business type (most searched)
        btype_counts = {}
        for s in searches:
            bt = s.get("business_type")
            if bt:
                btype_counts[bt] = btype_counts.get(bt, 0) + 1

        preferred_btype = max(btype_counts, key=btype_counts.get) if btype_counts else None

        # Average location features from favorites (what they like)
        fav_features = {"rent_normalized": 0, "crowd_normalized": 0,
                        "accessibility_normalized": 0, "competition_normalized": 0}
        fav_count = 0

        for f in favorites:
            lat = f.get("lat") or f.get("latitude")
            lon = f.get("lon") or f.get("longitude")
            if lat and lon:
                # Find closest locality
                closest = self._find_closest_locality(float(lat), float(lon), localities)
                if closest:
                    for k in fav_features:
                        fav_features[k] += closest.get(k, 0)
                    fav_count += 1

        if fav_count > 0:
            fav_features = {k: v / fav_count for k, v in fav_features.items()}

        return {
            "avg_weights": avg_weights,
            "preferred_business_type": preferred_btype,
            "fav_features": fav_features,
            "has_favorites": fav_count > 0,
            "search_count": weight_count,
        }

    def _find_closest_locality(self, lat: float, lon: float, localities: Dict) -> Optional[Dict]:
        """Find the closest locality to given coordinates."""
        best = None
        best_dist = float("inf")

        locs = localities if not isinstance(localities, dict) or "localities" not in localities else localities.get("localities", {})

        for loc in (locs.values() if isinstance(locs, dict) else locs):
            loc_lat = loc.get("lat")
            loc_lon = loc.get("lon")
            if loc_lat is None or loc_lon is None:
                continue
            dist = ((lat - loc_lat) ** 2 + (lon - loc_lon) ** 2) ** 0.5
            if dist < best_dist:
                best_dist = dist
                best = loc

        return best

    def _compute_similarity(self, locality: Dict, profile: Dict) -> float:
        """Compute how well a locality matches the user profile."""
        score = 0.0
        weights = profile["avg_weights"]

        # Weighted criteria match
        score += weights.get("rent", 0.25) * locality.get("rent_normalized", 0)
        score += weights.get("crowd", 0.25) * locality.get("crowd_normalized", 0)
        score += weights.get("competition", 0.25) * locality.get("competition_normalized", 0)
        score += weights.get("accessibility", 0.25) * locality.get("accessibility_normalized", 0)

        # Bonus for preferred business type
        if profile.get("preferred_business_type"):
            bt = profile["preferred_business_type"]
            bt_count = locality.get("business_types", {}).get(bt, 0)
            if bt_count > 0:
                score += 0.15  # 15% bonus

        # Bonus for similarity to favorited locations
        if profile.get("has_favorites"):
            fav = profile["fav_features"]
            similarity = 0
            for key in ["rent_normalized", "crowd_normalized", "accessibility_normalized", "competition_normalized"]:
                diff = abs(locality.get(key, 0) - fav.get(key, 0))
                similarity += (1 - diff) * 0.25
            score = score * 0.7 + similarity * 0.3  # Blend

        return min(score, 1.0)

    def _generate_reason(self, locality: Dict, profile: Dict) -> str:
        """Generate a human-readable reason for the recommendation."""
        reasons = []

        weights = profile["avg_weights"]
        top_criterion = max(weights, key=weights.get)

        criterion_map = {
            "rent": ("affordable", "rent_normalized"),
            "crowd": ("high foot traffic", "crowd_normalized"),
            "competition": ("strong market activity", "competition_normalized"),
            "accessibility": ("well-connected transit", "accessibility_normalized"),
        }

        if top_criterion in criterion_map:
            label, field = criterion_map[top_criterion]
            val = locality.get(field, 0)
            if val > 0.5:
                reasons.append(f"Matches your preference for {label}")

        if profile.get("preferred_business_type"):
            bt = profile["preferred_business_type"]
            count = locality.get("business_types", {}).get(bt, 0)
            if count > 0:
                reasons.append(f"Has {count} {bt} businesses nearby")

        if not reasons:
            reasons.append("Similar to locations you've explored")

        return ". ".join(reasons)


# ============================================================================
# UNIFIED ML ENGINE
# ============================================================================

class MLEngine:
    """Unified interface for all ML features."""

    def __init__(self, localities_data: Dict, precomputed_data: Optional[Dict] = None):
        self.localities_data = localities_data
        self.clusterer = LocationClusterer(n_clusters=5)
        self.weight_recommender = SmartWeightRecommender()
        self.personalizer = PersonalizedRecommender()
        self.meta: Dict = {}

        if precomputed_data and self._load_precomputed(precomputed_data):
            return

        # Offline fallback: train on initialization
        self._train_all()

    def _load_precomputed(self, data: Dict) -> bool:
        try:
            clusters = data.get("clusters") or {}
            profiles = clusters.get("profiles") or {}
            labels = clusters.get("labels") or {}
            smart = data.get("smart_weights") or {}
            if not profiles or not labels or not smart:
                return False

            self.clusterer.cluster_profiles = {int(k): v for k, v in profiles.items()}
            self.clusterer.cluster_labels = {k: int(v) for k, v in labels.items()}
            self.clusterer.is_trained = True

            self.weight_recommender.recommendations = {
                btype: info.get("weights", {}) for btype, info in smart.items()
            }
            self.weight_recommender.is_trained = True
            self.meta = data.get("meta") or {}
            print(
                f"ML Engine loaded from precomputed JSON "
                f"({len(self.clusterer.cluster_profiles)} profiles, {len(self.weight_recommender.recommendations)} weight presets)"
            )
            return True
        except Exception as e:
            print(f"Precomputed ML load failed, falling back to train: {e}")
            return False

    def _train_all(self):
        """Train all models on startup."""
        print("Training ML models...")

        # Train clustering
        try:
            summary = self.clusterer.train(self.localities_data)
            cluster_count = len(self.clusterer.cluster_profiles)
            print(f"   Clustering: {cluster_count} zone profiles created")
        except Exception as e:
            print(f"   Clustering failed: {e}")

        # Train weight recommender
        try:
            recs = self.weight_recommender.train(self.localities_data)
            print(f"   Smart Weights: {len(recs)} business type profiles learned")
        except Exception as e:
            print(f"   Smart Weights failed: {e}")

        print("ML models ready!")

    def get_cluster_summary(self) -> Dict:
        """Get cluster overview."""
        return self.clusterer.get_cluster_summary(self.localities_data)

    def get_cluster_map_data(self) -> List[Dict]:
        """Get all localities with cluster colors for map overlay."""
        return self.clusterer.get_all_with_clusters(self.localities_data)

    def get_locality_cluster(self, locality_id: str) -> Optional[Dict]:
        """Get cluster for a specific locality."""
        return self.clusterer.get_locality_cluster(locality_id)

    def get_smart_weights(self, business_type: str) -> Optional[Dict]:
        """Get ML-recommended weights for a business type."""
        return self.weight_recommender.get_recommendation(business_type)

    def get_all_smart_weights(self) -> Dict:
        """Get all weight recommendations."""
        return self.weight_recommender.get_all_recommendations()

    def get_personalized_recommendations(
        self,
        user_searches: List[Dict],
        user_favorites: List[Dict],
        limit: int = 5,
    ) -> List[Dict]:
        """Get personalized location recommendations for a user."""
        return self.personalizer.recommend_from_history(
            user_searches=user_searches,
            user_favorites=user_favorites,
            localities_data=self.localities_data,
            limit=limit,
        )
