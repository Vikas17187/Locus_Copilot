"""
Google Maps Places API (New) Integration with Strict Safety Controls.

Safety controls:
- Dedicated GOOGLE_MAPS_API_KEY only (no cross-service fallback).
- Persistent cache across serverless instances via Redis (if REDIS_URL is set)
  or database kv_cache table (SQLite/PostgreSQL), with in-memory fallback.
- Hard daily circuit breaker tracked in DB/Redis BEFORE dispatching HTTP calls.
- Short 5s upstream timeout and minimal FieldMask so requests cannot stall.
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
from typing import Dict, Optional, Tuple

try:
    from .database import get_kv_cache, set_kv_cache
except ImportError:
    try:
        from database import get_kv_cache, set_kv_cache
    except ImportError:
        get_kv_cache = None
        set_kv_cache = None

logger = logging.getLogger(__name__)

# Load local .env safely if present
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

CACHE_TTL_SECONDS = 14 * 86400
MAX_DAILY_CALLS = int(os.getenv("MAX_GOOGLE_CALLS_PER_DAY", "50"))
PLACES_TIMEOUT_SECONDS = float(os.getenv("PLACES_TIMEOUT_SECONDS", "5"))
GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
REDIS_URL = os.getenv("REDIS_URL", "").strip()

_io_lock = threading.Lock()
_mem_cache: Dict[str, Tuple[float, Dict]] = {}
_redis_client = None
_redis_attempted = False

TYPE_MAPPING = {
    "medical": ["hospital", "doctor", "pharmacy"],
    "restaurant": ["restaurant", "cafe", "bakery"],
    "laptop": ["electronics_store"],
    "mobile": ["cell_phone_store", "electronics_store"],
    "automobile": ["car_repair", "car_dealer"],
    "stationery": ["book_store"],
}


def _get_redis():
    global _redis_client, _redis_attempted
    if _redis_attempted:
        return _redis_client
    _redis_attempted = True
    if not REDIS_URL:
        return None
    try:
        import redis  # Optional dependency
        _redis_client = redis.from_url(REDIS_URL, socket_connect_timeout=2, socket_timeout=2, decode_responses=True)
        _redis_client.ping()
        logger.info("Connected to Redis cache for Places API.")
    except Exception as e:
        logger.warning("Redis unavailable, falling back to DB kv_cache: %s", e)
        _redis_client = None
    return _redis_client


def _cache_get(cache_key: str) -> Optional[Dict]:
    r = _get_redis()
    if r is not None:
        try:
            raw = r.get(cache_key)
            if raw:
                return json.loads(raw)
        except Exception as e:
            logger.debug("Redis get error: %s", e)

    if get_kv_cache is not None:
        val = get_kv_cache(cache_key)
        if isinstance(val, dict):
            return val

    with _io_lock:
        entry = _mem_cache.get(cache_key)
        if entry and entry[0] > time.time():
            return copy.deepcopy(entry[1])
        elif entry:
            _mem_cache.pop(cache_key, None)
    return None


def _cache_set(cache_key: str, data: Dict, ttl_seconds: int = CACHE_TTL_SECONDS) -> None:
    with _io_lock:
        _mem_cache[cache_key] = (time.time() + ttl_seconds, copy.deepcopy(data))

    r = _get_redis()
    if r is not None:
        try:
            r.setex(cache_key, int(ttl_seconds), json.dumps(data))
            return
        except Exception as e:
            logger.debug("Redis set error: %s", e)

    if set_kv_cache is not None:
        set_kv_cache(cache_key, data, ttl_seconds=ttl_seconds)


def _normalize_business_type(business_type: str) -> str:
    btype = (business_type or "restaurant").strip().lower()
    return "stationery" if btype == "stationary" else btype


def _reserve_daily_quota() -> Tuple[bool, int]:
    """Atomically check and increment daily quota BEFORE dispatching HTTP call."""
    today = datetime.now().strftime("%Y-%m-%d")
    quota_key = f"places_quota:{today}"

    r = _get_redis()
    if r is not None:
        try:
            new_count = int(r.incr(quota_key))
            if new_count == 1:
                r.expire(quota_key, 2 * 86400)
            if new_count > MAX_DAILY_CALLS:
                return False, new_count - 1
            return True, new_count
        except Exception as e:
            logger.debug("Redis quota error, falling back to DB: %s", e)

    with _io_lock:
        current = _cache_get(quota_key) or {"date": today, "count": 0}
        count = int(current.get("count", 0)) if current.get("date") == today else 0
        if count >= MAX_DAILY_CALLS:
            return False, count
        new_count = count + 1
        _cache_set(
            quota_key,
            {"date": today, "count": new_count, "last_call": datetime.now().isoformat()},
            ttl_seconds=2 * 86400,
        )
        return True, new_count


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
    Uses persistent Redis/DB caching with a 14-day TTL and 5s timeout.
    """
    api_key = GOOGLE_MAPS_API_KEY or os.getenv("GOOGLE_MAPS_API_KEY", "").strip()
    if not api_key:
        return {"success": False, "source": "no_key", "error": "Google Maps API key not configured"}

    btype = _normalize_business_type(business_type)
    requested_m = max(100, int(float(radius_km) * 1000))
    radius_m = min(requested_m, 5000)
    cache_key = f"places_v2:{round(lat, 3)}_{round(lon, 3)}_{radius_m}_{btype}"

    cached_data = _cache_get(cache_key)
    if cached_data and cached_data.get("success"):
        out = copy.deepcopy(cached_data)
        out["source"] = "cache"
        out["effective_radius_m"] = radius_m
        return out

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
        with urllib.request.urlopen(req, timeout=PLACES_TIMEOUT_SECONDS) as resp:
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
                rating = float(p.get("rating") or 0.0)
                reviews = int(p.get("userRatingCount") or 0)

                dist_m = _haversine_meters(lat, lon, p_lat, p_lon) if (p_lat is not None and p_lon is not None) else 0
                competitors.append({
                    "name": name,
                    "rating": rating if rating > 0 else None,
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
            avg_rating = round(rating_sum / rated_count, 2) if rated_count > 0 else None

            result = {
                "success": True,
                "source": "live_google_places",
                "competitor_count": len(competitors),
                "rated_competitor_count": rated_count,
                "total_footfall_reviews": total_reviews,
                "avg_competitor_rating": avg_rating,
                "top_competitors": competitors[:8],
                "effective_radius_m": radius_m,
                "queried_at": datetime.now().isoformat(),
            }

            _cache_set(cache_key, result, ttl_seconds=CACHE_TTL_SECONDS)
            return copy.deepcopy(result)

    except urllib.error.HTTPError as e:
        logger.warning("Google Places API HTTP %s", e.code)
        return {"success": False, "source": "api_error", "error": f"Upstream Places API error (HTTP {e.code})"}
    except Exception as e:
        logger.warning("Google Places API exception: %s", e)
        return {"success": False, "source": "exception", "error": "Unable to retrieve live Places telemetry"}
