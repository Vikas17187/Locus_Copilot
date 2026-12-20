"""
Google Maps Places API (New) Integration with Strict Safety Controls.

Safety controls:
- Dedicated GOOGLE_MAPS_API_KEY only (no cross-service fallback).
- Hard daily circuit breaker incremented atomically BEFORE dispatching HTTP calls.
- 14-day cache with expired-entry pruning and immutable copy return.
- Minimal FieldMask.
"""

import copy
import json
import logging
import math
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Dict, Tuple

logger = logging.getLogger(__name__)

# Load local .env safely if present (handles optional `export ` prefix and quoted values)
_env_path = Path(__file__).parent.parent / ".env"
if _env_path.exists():
    try:
        with open(_env_path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:].strip()
                k, v = line.split("=", 1)
                val = v.strip().strip('"').strip("'")
                os.environ.setdefault(k.strip(), val)
    except Exception:
        pass

is_vercel = bool(
    os.getenv("VERCEL") == "1"
    or os.environ.get("VERCEL_ENV")
    or not os.access(Path(__file__).parent, os.W_OK)
)
CACHE_DIR = Path("/tmp/cache") if is_vercel else Path(__file__).parent / "cache"
try:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
except Exception:
    CACHE_DIR = Path("/tmp/cache")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)

CACHE_FILE = CACHE_DIR / "places_cache.json"
QUOTA_FILE = CACHE_DIR / "quota_tracker.json"
CACHE_TTL_SECONDS = 14 * 86400
MAX_CACHE_ENTRIES = 500
MAX_DAILY_CALLS = int(os.getenv("MAX_GOOGLE_CALLS_PER_DAY", "50"))
GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()

_io_lock = threading.Lock()

TYPE_MAPPING = {
    "medical": ["hospital", "doctor", "pharmacy"],
    "restaurant": ["restaurant", "cafe", "bakery"],
    "laptop": ["electronics_store"],
    "mobile": ["cell_phone_store", "electronics_store"],
    "automobile": ["car_repair", "car_dealer"],
    "stationery": ["book_store"],
}


def _normalize_business_type(business_type: str) -> str:
    btype = (business_type or "restaurant").strip().lower()
    if btype == "stationary":
        return "stationery"
    return btype


def _atomic_write_json(path: Path, payload: Dict) -> None:
    tmp_path = path.with_suffix(".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    os.replace(tmp_path, path)


def _get_daily_call_count() -> Tuple[str, int]:
    today = datetime.now().strftime("%Y-%m-%d")
    if not QUOTA_FILE.exists():
        return today, 0
    try:
        with open(QUOTA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            if data.get("date") == today:
                return today, int(data.get("count", 0))
    except Exception:
        pass
    return today, 0


def _reserve_daily_quota() -> Tuple[bool, int]:
    """Atomically check and increment quota BEFORE dispatching the external HTTP call."""
    with _io_lock:
        today, count = _get_daily_call_count()
        if count >= MAX_DAILY_CALLS:
            return False, count
        new_count = count + 1
        try:
            _atomic_write_json(
                QUOTA_FILE,
                {"date": today, "count": new_count, "last_call": datetime.now().isoformat()},
            )
        except Exception as e:
            logger.warning("Could not persist quota tracker: %s", e)
        return True, new_count


def _load_cache() -> Dict:
    if not CACHE_FILE.exists():
        return {}
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _prune_and_save_cache(cache: Dict) -> None:
    now = time.time()
    fresh = {
        k: v
        for k, v in cache.items()
        if isinstance(v, dict) and (now - v.get("timestamp", 0)) < CACHE_TTL_SECONDS
    }
    if len(fresh) > MAX_CACHE_ENTRIES:
        sorted_keys = sorted(fresh.keys(), key=lambda k: fresh[k].get("timestamp", 0), reverse=True)
        fresh = {k: fresh[k] for k in sorted_keys[:MAX_CACHE_ENTRIES]}
    try:
        _atomic_write_json(CACHE_FILE, fresh)
    except Exception as e:
        logger.warning("Could not save places cache: %s", e)


def _haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(delta_lambda / 2.0) ** 2)
    )
    return 2.0 * r * math.asin(math.sqrt(max(0.0, min(1.0, a))))


def fetch_live_competitors_and_footfall(
    lat: float,
    lon: float,
    radius_km: float = 3.0,
    business_type: str = "restaurant",
) -> Dict:
    """
    Fetch competitors and footfall metrics from Google Places API (New).
    """
    api_key = GOOGLE_MAPS_API_KEY or os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
    if not api_key:
        return {"success": False, "source": "no_key", "error": "Google Maps API key not configured"}

    btype = _normalize_business_type(business_type)
    requested_m = max(100, int(float(radius_km) * 1000))
    radius_m = min(requested_m, 5000)
    cache_key = f"{round(lat, 3)}_{round(lon, 3)}_{radius_m}_{btype}"

    with _io_lock:
        cache = _load_cache()
        cached_entry = cache.get(cache_key)
        if cached_entry and (time.time() - cached_entry.get("timestamp", 0)) < CACHE_TTL_SECONDS:
            cached_data = copy.deepcopy(cached_entry["data"])
            cached_data["source"] = "cache"
            cached_data["effective_radius_m"] = radius_m
            return cached_data

    allowed, reserved_count = _reserve_daily_quota()
    if not allowed:
        return {
            "success": False,
            "source": "safety_circuit_breaker",
            "message": f"Daily limit of {MAX_DAILY_CALLS} Google API calls reached.",
        }

    included_types = TYPE_MAPPING.get(btype, ["store", "point_of_interest"])
    places_url = "https://places.googleapis.com/v1/places:searchNearby"
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "places.displayName,places.location,places.rating,places.userRatingCount,places.types",
    }
    payload = {
        "includedTypes": included_types,
        "maxResultCount": 15,
        "locationRestriction": {
            "circle": {
                "center": {"latitude": lat, "longitude": lon},
                "radius": float(radius_m),
            }
        },
    }

    try:
        req = urllib.request.Request(
            places_url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            logger.info("Google Places call #%s/%s for %s near (%.3f, %.3f)", reserved_count, MAX_DAILY_CALLS, btype, lat, lon)

            competitors = []
            total_reviews = 0
            rating_sum = 0.0
            rated_count = 0

            for p in data.get("places", []):
                p_loc = p.get("location", {})
                p_lat = p_loc.get("latitude")
                p_lon = p_loc.get("longitude")
                name = p.get("displayName", {}).get("text", "Unknown Business")
                rating = p.get("rating", 0.0)
                reviews = p.get("userRatingCount", 0)

                dist_m = _haversine_meters(lat, lon, p_lat, p_lon) if (p_lat is not None and p_lon is not None) else 0
                competitors.append({
                    "name": name,
                    "rating": rating,
                    "reviews": reviews,
                    "lat": p_lat,
                    "lon": p_lon,
                    "distance_meters": round(dist_m),
                    "types": p.get("types", []),
                })
                total_reviews += reviews
                if rating > 0:
                    rating_sum += rating
                    rated_count += 1

            competitors.sort(key=lambda x: x["distance_meters"])
            avg_rating = round(rating_sum / rated_count, 2) if rated_count > 0 else 0.0

            result = {
                "success": True,
                "source": "live_google_places",
                "competitor_count": len(competitors),
                "total_footfall_reviews": total_reviews,
                "avg_competitor_rating": avg_rating,
                "top_competitors": competitors[:8],
                "effective_radius_m": radius_m,
                "queried_at": datetime.now().isoformat(),
            }

            with _io_lock:
                cache = _load_cache()
                cache[cache_key] = {"timestamp": time.time(), "data": result}
                _prune_and_save_cache(cache)

            return copy.deepcopy(result)

    except urllib.error.HTTPError as e:
        logger.warning("Google Places API HTTP %s", e.code)
        return {"success": False, "source": "api_error", "error": f"Upstream Places API error (HTTP {e.code})"}
    except Exception as e:
        logger.warning("Google Places API exception: %s", e)
        return {"success": False, "source": "exception", "error": "Unable to retrieve live Places telemetry"}
