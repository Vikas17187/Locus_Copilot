"""
FastAPI Backend for Location Recommendation System.
Endpoints:
- GET /api/localities - List all localities
- GET /api/criteria - Get criterion metadata
- POST /api/analyze - Rank locations based on user input
- POST /api/auth/register - Register new user
- POST /api/auth/login - Login user
- GET /health - Health check
"""

from fastapi import FastAPI, HTTPException, Depends, Header, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from typing import Dict, List, Optional, Any
import asyncio
import json
import logging
import math
import os
import re
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

logger = logging.getLogger(__name__)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: Dict[str, deque] = defaultdict(deque)


def _check_rate_limit(request: Request, bucket: str, max_calls: int, window_s: int = 60) -> None:
    client_ip = (request.headers.get("x-forwarded-for", "").split(",")[0].strip()
                 or (request.client.host if request.client else "unknown"))
    key = f"{bucket}:{client_ip}"
    now = time.monotonic()
    with _RATE_LOCK:
        dq = _RATE_BUCKETS[key]
        while dq and (now - dq[0]) > window_s:
            dq.popleft()
        if len(dq) >= max_calls:
            raise HTTPException(status_code=429, detail="Too many requests. Please wait and try again.")
        dq.append(now)

try:
    from .scoring_engine import ScoringEngine, load_localities
    from .database import (
        init_database, create_user, get_user_by_email, get_user_by_id, verify_password,
        save_search, get_user_searches, save_preference, get_user_preferences, delete_preference,
        add_favorite, favorite_exists, get_user_favorites, remove_favorite, get_all_users,
        get_user_stats, deactivate_user, activate_user, update_last_login,
        save_contact_message, get_contact_messages
    )
    from .auth import create_token, verify_token, extract_token_from_header
    from .ml_engine import MLEngine
    from .google_maps import fetch_live_competitors_and_footfall
    from .ai_memo import generate_due_diligence_memo
    from .hedonic_model import hedonic_predictor
except ImportError:
    from scoring_engine import ScoringEngine, load_localities
    from database import (
        init_database, create_user, get_user_by_email, get_user_by_id, verify_password,
        save_search, get_user_searches, save_preference, get_user_preferences, delete_preference,
        add_favorite, favorite_exists, get_user_favorites, remove_favorite, get_all_users,
        get_user_stats, deactivate_user, activate_user, update_last_login,
        save_contact_message, get_contact_messages
    )
    from auth import create_token, verify_token, extract_token_from_header
    from ml_engine import MLEngine
    from google_maps import fetch_live_competitors_and_footfall
    from ai_memo import generate_due_diligence_memo
    from hedonic_model import hedonic_predictor


# ============================================================================
# Initialize App
# ============================================================================

app = FastAPI(
    title="Locus Copilot API",
    description="Location Recommendation Engine for Chennai",
    version="1.0.0"
)

# Enable CORS for frontend & Vercel deployments
origins_env = os.getenv("LOCUS_ALLOWED_ORIGINS", "http://localhost:8080,http://127.0.0.1:8080,http://localhost:3000,http://127.0.0.1:3000,https://vikas-locus.vercel.app")
allowed_origins = [origin.strip() for origin in origins_env.split(",") if origin.strip()]
allow_all_origins = "*" in allowed_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins or ["http://localhost:8080"],
    allow_origin_regex=r"^https://vikas-locus(-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=not allow_all_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    return response


# L1: Lazy DB init so cold /api/health, /api/localities, and /api/analyze avoid DDL overhead
_DB_INIT_LOCK = threading.Lock()
_DB_INITIALIZED = False


def ensure_db_ready() -> None:
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    with _DB_INIT_LOCK:
        if _DB_INITIALIZED:
            return
        init_database()
        _DB_INITIALIZED = True

# Load data & precomputed ML bundle (zero cold-start pandas/sklearn overhead)
BACKEND_DIR = Path(__file__).parent
localities_path = BACKEND_DIR / "localities.json"
precomputed_path = BACKEND_DIR / "ml_precomputed.json"
precomputed_ml_data = None
slim_localities_cache: List[Dict[str, Any]] = []

if precomputed_path.exists():
    try:
        with open(precomputed_path, "r", encoding="utf-8") as f:
            precomputed_ml_data = json.load(f)
        print("Precomputed ML JSON loaded")
    except Exception as e:
        print(f"Error loading precomputed ML JSON: {e}")

try:
    if localities_path.exists():
        localities_data = load_localities(localities_path)
        print("Localities loaded from JSON")
    else:
        try:
            from .database import get_all_localities_from_db
        except ImportError:
            from database import get_all_localities_from_db

        localities_data = get_all_localities_from_db()
        print(f"Localities loaded from DB (count: {len(localities_data.get('localities', {}))})")

    scoring_engine = ScoringEngine(
        localities_data,
        precomputed_predictions=(precomputed_ml_data or {}).get("predictions"),
    )
    slim_localities_cache = [
        {
            "id": loc.get("id", loc_id),
            "name": loc.get("locality_name") or loc.get("name", ""),
            "sublabel": loc.get("sublabel", ""),
            "lat": loc.get("lat"),
            "lon": loc.get("lon"),
        }
        for loc_id, loc in sorted(
            localities_data.get("localities", {}).items(),
            key=lambda kv: (kv[1].get("name", ""), kv[1].get("sublabel", "")),
        )
    ]
except Exception as e:
    print(f"Error loading localities: {e}")
    localities_data = None
    scoring_engine = None

# Skip blocking DB DDL on Vercel cold start; runs lazily on first DB-backed route
if not os.getenv("VERCEL"):
    try:
        ensure_db_ready()
        print("Database initialized successfully")
    except Exception as e:
        print(f"Error initializing database: {e}")

# Initialize ML Engine from precomputed JSON (no sklearn fit on cold start)
ml_engine = None
if localities_data:
    try:
        ml_engine = MLEngine(localities_data, precomputed_data=precomputed_ml_data)
        print("ML Engine initialized successfully")
    except Exception as e:
        print(f"ML Engine failed to initialize: {e}")
        ml_engine = None
    try:
        if hedonic_predictor and not hedonic_predictor.is_available:
            hedonic_predictor.ensure_ready(localities_data)
    except Exception as e:
        print(f"Hedonic model initialization failed: {e}")


# ============================================================================
# Dependency: Get current user from JWT token
# ============================================================================

def get_current_user(authorization: Optional[str] = Header(None)):
    """Get current user from Authorization header; FAIL CLOSED if DB unavailable or user missing (S3)."""
    if not authorization:
        raise HTTPException(status_code=401, detail="Not authenticated")

    token = extract_token_from_header(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Invalid token format")

    payload = verify_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    try:
        ensure_db_ready()
        db_user = get_user_by_id(payload["user_id"])
    except Exception as e:
        logger.error("Auth DB check unavailable: %s", e)
        raise HTTPException(status_code=503, detail="Authentication service temporarily unavailable")

    if db_user is None:
        raise HTTPException(status_code=401, detail="Account not found or session revoked")
    if not db_user.get("is_active", 1):
        raise HTTPException(status_code=401, detail="User account is inactive")

    payload["is_admin"] = bool(db_user.get("is_admin", 0))
    payload["email"] = db_user.get("email", payload["email"])
    return payload

def get_admin_user(current_user: dict = Depends(get_current_user)):
    """Ensure current user is admin"""
    if not current_user.get("is_admin"):
        raise HTTPException(status_code=403, detail="Admin access required")
    
    return current_user


# ============================================================================
# Pydantic Models
# ============================================================================

class AnalyzeRequest(BaseModel):
    reference_lat: float = Field(..., ge=-90.0, le=90.0)
    reference_lon: float = Field(..., ge=-180.0, le=180.0)
    search_radius_km: float = Field(5.0, ge=0.5, le=30.0)
    weights: Dict[str, float]
    business_type: Optional[str] = None
    limit: int = Field(10, ge=1, le=50)

    @field_validator("weights")
    @classmethod
    def validate_weights_finite_non_negative(cls, v: Dict[str, float]) -> Dict[str, float]:
        if not v:
            raise ValueError("Weights must not be empty")
        cleaned = {}
        for k, val in v.items():
            fval = float(val)
            if not math.isfinite(fval) or fval < 0:
                raise ValueError("Weights must be finite non-negative numbers")
            cleaned[k] = fval
        if sum(cleaned.values()) <= 0:
            raise ValueError("Weights must sum to a positive value")
        return cleaned

    @field_validator("business_type")
    @classmethod
    def normalize_business_type(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        b = v.strip().lower()
        return "stationery" if b == "stationary" else (b or None)


class LocationScore(BaseModel):
    id: str
    name: str
    locality_name: str
    sublabel: str = ""
    display_label: str = ""
    landmark: str = ""
    street: str = ""
    lat: float
    lon: float
    display_lat: float = 0.0
    display_lon: float = 0.0
    score: float
    score_percent: float
    breakdown: Dict[str, float]
    distance_km: float
    hex_boundary: List[List[float]] = []
    why_summary: str = ""
    features: Dict
    constraint_details: Dict = {}
    ml_fair_rent: Optional[float] = None
    rent_arbitrage_pct: Optional[float] = None
    arbitrage_verdict: Optional[str] = None


class AnalyzeResponse(BaseModel):
    success: bool
    reference_location: Dict
    results: List[LocationScore]
    stats: Dict
    data_quality: Dict
    live_google_intelligence: Optional[Dict] = None


# ============================================================================
# Auth Models
# ============================================================================

class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=72)
    full_name: str = Field("", max_length=120)

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str) -> str:
        cleaned = (v or "").strip()
        if not _EMAIL_RE.match(cleaned):
            raise ValueError("Please enter a valid email address")
        return cleaned


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=1, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class SaveSearchRequest(BaseModel):
    locality_name: str = Field(..., min_length=1, max_length=160)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    search_radius: float = Field(..., ge=0.5, le=30.0)
    business_type: Optional[str] = Field(None, max_length=40)
    weights: Dict[str, float]
    result_count: int = Field(..., ge=0, le=5000)


class SavePreferenceRequest(BaseModel):
    preference_name: str = Field(..., min_length=1, max_length=160)
    weights: Dict[str, float]
    business_type: Optional[str] = Field(None, max_length=40)
    search_radius: float = Field(5.0, ge=0.5, le=30.0)
    description: str = Field("", max_length=500)


class AddFavoriteRequest(BaseModel):
    location_id: str = Field(..., min_length=1, max_length=128)
    location_name: str = Field(..., min_length=1, max_length=160)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    notes: str = Field("", max_length=500)


class DueDiligenceRequest(BaseModel):
    locality_id: Optional[str] = Field(None, max_length=128)
    locality_name: str = Field(..., min_length=1, max_length=160)
    business_type: str = Field("restaurant", max_length=40)
    score: float = Field(75.0, ge=0.0, le=100.0)
    radius_km: float = Field(5.0, ge=0.5, le=30.0)
    cluster_info: Optional[Dict[str, Any]] = None
    features: Optional[Dict[str, Any]] = None
    google_intel: Optional[Dict[str, Any]] = None
    ml_fair_rent: Optional[float] = None
    rent_arbitrage_pct: Optional[float] = None


class ContactRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    email: str = Field(..., min_length=3, max_length=255)
    subject: Optional[str] = Field(None, max_length=200)
    message: str = Field(..., min_length=1, max_length=5000)

# ============================================================================
# Endpoints
# ============================================================================

@app.get("/health", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "service": "Locus Copilot API",
        "data_loaded": localities_data is not None,
    }


@app.get("/api/localities", tags=["Data"])
async def get_localities(response: Response, full: bool = Query(False)):
    """List processed Chennai zones (slim payload + cache headers for fast autocomplete)."""
    if not localities_data:
        raise HTTPException(status_code=503, detail="Data not loaded")

    response.headers["Cache-Control"] = "public, max-age=3600, s-maxage=86400, stale-while-revalidate=604800"
    if full:
        locs = sorted(localities_data["localities"].values(), key=lambda x: x.get("name", ""))
        return {"count": len(locs), "localities": locs}

    return {
        "count": len(slim_localities_cache),
        "localities": slim_localities_cache,
    }


@app.get("/api/places/intel", tags=["Analysis"])
async def get_places_intelligence(
    raw_request: Request,
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    radius_km: float = Query(3.0, ge=0.5, le=15.0),
    business_type: str = Query("restaurant", max_length=40),
):
    """Fetch nearby competitors asynchronously without blocking /api/analyze."""
    _check_rate_limit(raw_request, "places_intel", max_calls=30, window_s=60)
    btype = (business_type or "restaurant").strip().lower()
    if btype == "stationary":
        btype = "stationery"
    return await asyncio.to_thread(
        fetch_live_competitors_and_footfall,
        lat,
        lon,
        radius_km,
        btype,
    )


@app.get("/api/criteria", tags=["Data"])
async def get_criteria(response: Response):
    """Get criterion metadata."""
    response.headers["Cache-Control"] = "public, max-age=3600, s-maxage=86400, stale-while-revalidate=604800"
    return {
        "criteria": ScoringEngine.CRITERIA,
        "description": "Weighted multi-criteria scoring for location ranking"
    }


@app.post("/api/analyze", tags=["Analysis"], response_model=AnalyzeResponse)
async def analyze_location(request: AnalyzeRequest, raw_request: Request):
    """
    Analyze a location and rank nearby areas.
    """
    _check_rate_limit(raw_request, "analyze", max_calls=30, window_s=60)
    if not localities_data or not scoring_engine:
        raise HTTPException(status_code=503, detail="Scoring engine not initialized")
    
    try:
        # Rank locations
        results = scoring_engine.rank_locations(
            reference_lat=request.reference_lat,
            reference_lon=request.reference_lon,
            search_radius_km=request.search_radius_km,
            weights=request.weights,
            limit=request.limit,
            business_type=request.business_type,
        )
        
        # Get stats
        stats = scoring_engine.get_criterion_stats()

        # Compute data quality coverage around selected area
        in_radius = []
        for locality in localities_data["localities"].values():
            lat = locality.get("lat")
            lon = locality.get("lon")
            if lat is None or lon is None:
                continue
            if ScoringEngine._haversine(request.reference_lat, request.reference_lon, lat, lon) <= request.search_radius_km:
                in_radius.append(locality)

        candidate_count = len(in_radius)
        if candidate_count > 0:
            poi_coverage = sum(1 for l in in_radius if l.get("poi_count", 0) > 0) / candidate_count
            transit_coverage = sum(1 for l in in_radius if l.get("transit_stops", 0) > 0) / candidate_count
            transit_2km_coverage = sum(1 for l in in_radius if (l.get("nearest_transit_km") or 999) <= 2.0) / candidate_count
            market_coverage = sum(1 for l in in_radius if l.get("shops", 0) > 0) / candidate_count
            rent_direct_count = sum(1 for l in in_radius if l.get("rent_source") == "direct")
            rent_signal_coverage = (
                sum(1 for l in in_radius if l.get("rent_source") in {"direct", "nearby_interpolated"}) / candidate_count
            )
            avg_rent_confidence = (
                sum(float(l.get("rent_confidence", 0.0)) for l in in_radius) / candidate_count
            )
            coverage_score = (
                (poi_coverage * 0.25)
                + (transit_2km_coverage * 0.2)
                + (market_coverage * 0.2)
                + (rent_signal_coverage * 0.2)
                + (avg_rent_confidence * 0.15)
            )
        else:
            poi_coverage = 0.0
            transit_coverage = 0.0
            transit_2km_coverage = 0.0
            market_coverage = 0.0
            rent_direct_count = 0
            rent_signal_coverage = 0.0
            avg_rent_confidence = 0.0
            coverage_score = 0.0

        if coverage_score >= 0.65:
            confidence = "high"
        elif coverage_score >= 0.4:
            confidence = "medium"
        else:
            confidence = "low"

        data_quality = {
            "coverage_percent": round(coverage_score * 100, 1),
            "confidence": confidence,
            "radius_candidates": candidate_count,
            "poi_coverage_percent": round(poi_coverage * 100, 1),
            "transit_coverage_percent": round(transit_coverage * 100, 1),
            "transit_within_2km_percent": round(transit_2km_coverage * 100, 1),
            "market_coverage_percent": round(market_coverage * 100, 1),
            "rent_direct_benchmark_count": rent_direct_count,
            "rent_estimated_count": candidate_count - rent_direct_count,
            "rent_signal_coverage_percent": round(rent_signal_coverage * 100, 1),
            "avg_rent_confidence_percent": round(avg_rent_confidence * 100, 1),
            "note": "Coverage combines nearby places, distance to transit (within 2 km), retail presence, and rent-estimate confidence.",
        }

        # Live Google Places intelligence is intentionally decoupled into GET /api/places/intel
        # so rankings return immediately without stalling the request or worker.
        return {
            "success": True,
            "reference_location": {
                "lat": request.reference_lat,
                "lon": request.reference_lon,
                "radius_km": request.search_radius_km,
            },
            "results": [LocationScore(**r) for r in results],
            "stats": stats,
            "data_quality": data_quality,
            "live_google_intelligence": None,
        }
    
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.exception("Analysis endpoint failed: %s", e)
        raise HTTPException(status_code=500, detail="Unable to complete spatial analysis.")


@app.get("/api/analyze/preset/{preset_name}", tags=["Analysis"])
async def analyze_preset(
    preset_name: str,
    reference_lat: float,
    reference_lon: float,
    raw_request: Request,
    search_radius_km: float = 5.0,
    business_type: Optional[str] = None,
    limit: int = 10,
):
    """
    Analyze using predefined weight presets.
    
    Presets:
    - "balanced": Equal weights (0.25 each)
    - "budget": Prioritize rent (0.4), then crowd (0.3), accessibility (0.2), competition (0.1)
    - "foot_traffic": Prioritize crowd (0.4), accessibility (0.3), rent (0.2), competition (0.1)
    - "low_competition": Prioritize low competition (0.35), rent (0.3), crowd (0.2), accessibility (0.15)
    """
    presets = {
        "balanced": {"rent": 0.25, "crowd": 0.25, "competition": 0.25, "accessibility": 0.25},
        "budget": {"rent": 0.4, "crowd": 0.3, "accessibility": 0.2, "competition": 0.1},
        "foot_traffic": {"crowd": 0.4, "accessibility": 0.3, "rent": 0.2, "competition": 0.1},
        "low_competition": {"competition": 0.35, "rent": 0.3, "crowd": 0.2, "accessibility": 0.15},
    }
    
    if preset_name not in presets:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown preset. Available: {list(presets.keys())}"
        )
    
    request = AnalyzeRequest(
        reference_lat=reference_lat,
        reference_lon=reference_lon,
        search_radius_km=search_radius_km,
        weights=presets[preset_name],
        business_type=business_type,
        limit=limit,
    )
    
    return await analyze_location(request, raw_request)


# ============================================================================
# Root
# ============================================================================

@app.get("/", tags=["Info"])
async def root():
    """API overview."""
    return {
        "name": "Locus Copilot API",
        "version": "1.0.0",
        "description": "Location recommendation engine for Chennai",
        "docs": "/docs",
        "health": "/health",
        "endpoints": {
            "criteria": "GET /api/criteria",
            "localities": "GET /api/localities",
            "analyze": "POST /api/analyze",
            "analyze_preset": "GET /api/analyze/preset/{preset_name}",
            "contact": "POST /api/contact",
        }
    }


# ============================================================================
# Contact Endpoints
# ============================================================================

@app.post("/api/contact", tags=["Contact"])
async def submit_contact_form(request: ContactRequest, raw_request: Request):
    """Submit a contact form message. Persists to Firestore and SQLite/Postgres."""
    _check_rate_limit(raw_request, "contact", max_calls=10, window_s=60)
    name = request.name.strip()
    email = request.email.strip()
    subject = (request.subject or "").strip()
    message = request.message.strip()

    if not name or not email or not message:
        raise HTTPException(status_code=400, detail="Name, email, and message are required.")

    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    try:
        saved = save_contact_message(name, email, subject, message)
        return {
            "success": True,
            "message": "Your message has been received.",
            "data": {
                "id": saved.get("id"),
                "name": name,
                "email": email,
                "subject": subject
            }
        }
    except Exception as e:
        logger.exception("Error saving contact message: %s", e)
        raise HTTPException(status_code=500, detail="Failed to save message. Please try again later.")


@app.get("/api/contact", tags=["Contact"])
async def list_contact_messages(
    limit: int = Query(50, ge=1, le=200),
    current_user: dict = Depends(get_admin_user),
):
    """Retrieve recent contact messages (admin only)."""
    try:
        messages = get_contact_messages(limit=limit)
        return {"success": True, "messages": messages, "count": len(messages)}
    except Exception as e:
        logger.exception("Error listing contact messages: %s", e)
        raise HTTPException(status_code=500, detail="Failed to retrieve messages.")


# ============================================================================
# Authentication Endpoints
# ============================================================================

@app.post("/api/auth/register", tags=["Authentication"])
async def register(request: RegisterRequest, raw_request: Request):
    """Register new user (bcrypt hashing runs off the event loop)."""
    _check_rate_limit(raw_request, "register", max_calls=10, window_s=60)
    ensure_db_ready()
    result = await asyncio.to_thread(create_user, request.email, request.password, request.full_name)

    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["message"])

    return {"success": True, "message": "User registered successfully"}


@app.post("/api/auth/login", tags=["Authentication"])
async def login(request: LoginRequest, raw_request: Request):
    """Login user and return JWT token (bcrypt check runs off the event loop)."""
    _check_rate_limit(raw_request, "login", max_calls=15, window_s=60)
    ensure_db_ready()
    user = await asyncio.to_thread(get_user_by_email, request.email)
    pw_ok = bool(user) and await asyncio.to_thread(verify_password, request.email, request.password)
    if not user or not pw_ok:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    if not user["is_active"]:
        raise HTTPException(status_code=401, detail="User account is inactive")

    await asyncio.to_thread(update_last_login, user["id"])
    token = create_token(user["id"], user["email"], bool(user["is_admin"]))

    return {
        "success": True,
        "token": token,
        "user": {
            "id": user["id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "is_admin": bool(user["is_admin"])
        }
    }


# ============================================================================
# User Endpoints
# ============================================================================

@app.get("/api/user/profile", tags=["User"])
async def get_profile(current_user: dict = Depends(get_current_user)):
    """Get user profile"""
    user = get_user_by_email(current_user["email"])
    if not user:
        raise HTTPException(status_code=404, detail="User account not found")
    return {
        "id": user["id"],
        "email": user["email"],
        "full_name": user.get("full_name", ""),
        "is_admin": bool(user.get("is_admin", 0)),
        "created_at": user.get("created_at", ""),
        "last_login": user.get("last_login")
    }


@app.post("/api/user/save-search", tags=["User"])
async def save_user_search(request: SaveSearchRequest, current_user: dict = Depends(get_current_user)):
    """Save search to history"""
    try:
        ok = save_search(
            user_id=current_user["user_id"],
            locality_name=request.locality_name,
            lat=request.latitude,
            lon=request.longitude,
            radius=request.search_radius,
            business_type=request.business_type,
            weights=request.weights,
            result_count=request.result_count
        )
        if not ok:
            raise HTTPException(status_code=500, detail="Could not persist search.")
        return {"success": True, "message": "Search saved"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("save_user_search failed: %s", e)
        raise HTTPException(status_code=400, detail="Unable to save search.")


@app.get("/api/user/searches", tags=["User"])
async def get_searches(current_user: dict = Depends(get_current_user)):
    """Get user search history"""
    searches = get_user_searches(current_user["user_id"], limit=100)
    return {"success": True, "searches": searches}


@app.post("/api/user/preferences", tags=["User"])
async def save_user_preference(request: SavePreferenceRequest, current_user: dict = Depends(get_current_user)):
    """Save search preference"""
    try:
        ok = save_preference(
            user_id=current_user["user_id"],
            preference_name=request.preference_name,
            weights=request.weights,
            business_type=request.business_type,
            search_radius=request.search_radius,
            description=request.description
        )
        if not ok:
            raise HTTPException(status_code=500, detail="Could not persist preference.")
        return {"success": True, "message": "Preference saved"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("save_user_preference failed: %s", e)
        raise HTTPException(status_code=400, detail="Unable to save preference.")


@app.get("/api/user/preferences", tags=["User"])
async def get_preferences(current_user: dict = Depends(get_current_user)):
    """Get user saved preferences"""
    prefs = get_user_preferences(current_user["user_id"])
    return {"success": True, "preferences": prefs}


@app.delete("/api/user/preferences/{preference_id}", tags=["User"])
async def remove_user_preference(preference_id: str, current_user: dict = Depends(get_current_user)):
    """Delete a saved weight preset owned by the current user (F9)."""
    deleted = delete_preference(preference_id, user_id=current_user["user_id"])
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved preset not found")
    return {"success": True, "message": "Preset deleted"}


@app.post("/api/user/favorites", tags=["User"])
async def add_user_favorite(request: AddFavoriteRequest, current_user: dict = Depends(get_current_user)):
    """Add location to favorites (deduplicated per user & H3 zone ID)."""
    try:
        if favorite_exists(current_user["user_id"], request.location_id):
            return {"success": True, "already_saved": True, "message": "Already saved"}
        ok = add_favorite(
            user_id=current_user["user_id"],
            location_id=request.location_id,
            location_name=request.location_name,
            lat=request.latitude,
            lon=request.longitude,
            notes=request.notes
        )
        if not ok:
            raise HTTPException(status_code=500, detail="Could not persist favorite.")
        return {"success": True, "already_saved": False, "message": "Added to favorites"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("add_user_favorite failed: %s", e)
        raise HTTPException(status_code=400, detail="Unable to save favorite.")


@app.get("/api/user/favorites", tags=["User"])
async def get_favorites(current_user: dict = Depends(get_current_user)):
    """Get user favorite locations"""
    favorites = get_user_favorites(current_user["user_id"])
    return {"success": True, "favorites": favorites}


@app.delete("/api/user/favorites/{favorite_id}", tags=["User"])
async def delete_favorite(favorite_id: str, current_user: dict = Depends(get_current_user)):
    """Remove favorite location (supports both local integer IDs and Firestore document IDs)"""
    try:
        remove_favorite(favorite_id, user_id=current_user["user_id"])
        return {"success": True, "message": "Removed from favorites"}
    except Exception as e:
        logger.exception("delete_favorite failed: %s", e)
        raise HTTPException(status_code=400, detail="Unable to remove favorite.")


# ============================================================================
# Admin Endpoints
# ============================================================================

@app.get("/api/admin/users", tags=["Admin"])
async def admin_get_users(current_user: dict = Depends(get_admin_user)):
    """Get all users (admin only)"""
    users = get_all_users()
    return {"success": True, "users": users}


@app.get("/api/admin/stats", tags=["Admin"])
async def admin_get_stats(current_user: dict = Depends(get_admin_user)):
    """Get system statistics (admin only)"""
    stats = get_user_stats()
    return {"success": True, "stats": stats}


@app.post("/api/admin/users/{user_id}/deactivate", tags=["Admin"])
async def admin_deactivate_user(user_id: int, current_user: dict = Depends(get_admin_user)):
    """Deactivate user account (admin only)"""
    if user_id == current_user.get("user_id"):
        raise HTTPException(status_code=400, detail="Cannot deactivate your own administrator account")
    try:
        updated = deactivate_user(user_id)
        if not updated:
            raise HTTPException(status_code=404, detail="User not found")
        return {"success": True, "message": "User deactivated"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("admin_deactivate_user failed: %s", e)
        raise HTTPException(status_code=400, detail="Unable to deactivate user.")


@app.post("/api/admin/users/{user_id}/activate", tags=["Admin"])
async def admin_activate_user(user_id: int, current_user: dict = Depends(get_admin_user)):
    """Reactivate user account (admin only)"""
    try:
        updated = activate_user(user_id)
        if not updated:
            raise HTTPException(status_code=404, detail="User not found")
        return {"success": True, "message": "User reactivated"}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("admin_activate_user failed: %s", e)
        raise HTTPException(status_code=400, detail="Unable to reactivate user.")


# ============================================================================
# ML / AI Endpoints
# ============================================================================

@app.get("/api/ml/clusters", tags=["ML"])
async def get_clusters():
    """Get all cluster zone profiles with stats"""
    if not ml_engine:
        raise HTTPException(status_code=503, detail="ML engine not available")
    summary = ml_engine.get_cluster_summary()
    return {"success": True, "clusters": summary}


@app.get("/api/ml/clusters/map", tags=["ML"])
async def get_cluster_map():
    """Get all localities with cluster assignments for map overlay"""
    if not ml_engine:
        raise HTTPException(status_code=503, detail="ML engine not available")
    data = ml_engine.get_cluster_map_data()
    return {"success": True, "localities": data, "count": len(data)}


@app.get("/api/ml/clusters/{locality_id}", tags=["ML"])
async def get_locality_cluster(locality_id: str):
    """Get cluster info for a specific locality"""
    if not ml_engine:
        raise HTTPException(status_code=503, detail="ML engine not available")
    info = ml_engine.get_locality_cluster(locality_id)
    if not info:
        raise HTTPException(status_code=404, detail="Locality not found or not clustered")
    return {"success": True, "cluster": info}


@app.get("/api/ml/smart-weights", tags=["ML"])
async def get_all_smart_weights():
    """Get ML-recommended weights for all business types"""
    if not ml_engine:
        raise HTTPException(status_code=503, detail="ML engine not available")
    recs = ml_engine.get_all_smart_weights()
    return {"success": True, "recommendations": recs}


@app.get("/api/ml/smart-weights/{business_type}", tags=["ML"])
async def get_smart_weights(business_type: str):
    """Get ML-recommended weights for a specific business type"""
    if not ml_engine:
        raise HTTPException(status_code=503, detail="ML engine not available")
    rec = ml_engine.get_smart_weights(business_type)
    if not rec:
        raise HTTPException(status_code=404, detail=f"No recommendation for '{business_type}'")
    return {"success": True, **rec}


@app.post("/api/ai/due-diligence", tags=["AI"])
async def get_due_diligence_report(req: DueDiligenceRequest, raw_request: Request):
    """Generate an AI Commercial Due-Diligence & Investment Memo using server-verified site metrics when available."""
    _check_rate_limit(raw_request, "ai_memo", max_calls=15, window_s=60)
    try:
        loc_features = req.features or {}
        cluster_info = req.cluster_info or {}
        ml_fair_rent = req.ml_fair_rent
        rent_arb_pct = req.rent_arbitrage_pct
        loc_name = req.locality_name
        btype = req.business_type.strip().lower()
        if btype == "stationary":
            btype = "stationery"

        # Prefer authoritative server-side locality data when resolvable
        server_loc = None
        if localities_data:
            locs = localities_data.get("localities", {})
            if req.locality_id and req.locality_id in locs:
                server_loc = (req.locality_id, locs[req.locality_id])
            else:
                target_name = req.locality_name.strip().lower()
                for k, v in locs.items():
                    if (v.get("locality_name") or v.get("name") or "").strip().lower() == target_name:
                        server_loc = (k, v)
                        break

        if server_loc:
            loc_id, raw_loc = server_loc
            loc_name = raw_loc.get("locality_name") or raw_loc.get("name") or loc_name
            loc_features = {
                "rent": raw_loc.get("rent"),
                "blended_rent": raw_loc.get("rent"),
                "rent_source": raw_loc.get("rent_source", "unknown"),
                "rent_quality": raw_loc.get("rent_quality", "estimated"),
                "poi_count": raw_loc.get("poi_count", 0),
                "transit_stops": raw_loc.get("transit_stops", 0),
                "transit_in_coverage": raw_loc.get("transit_in_coverage", False),
                "nearest_transit_km": raw_loc.get("nearest_transit_km"),
                "nearest_transit_name": raw_loc.get("nearest_transit_name", ""),
                "shops": raw_loc.get("shops", 0),
            }
            if ml_engine:
                c_info = ml_engine.get_locality_cluster(loc_id)
                if c_info:
                    cluster_info = c_info
            # A6: Only compare ML fair rent on direct source CSV rows
            if raw_loc.get("rent_source") == "direct" and hedonic_predictor and hedonic_predictor.is_available:
                ml_fair_rent, rent_arb_pct, _ = hedonic_predictor.predict_fair_rent(raw_loc)
            else:
                ml_fair_rent, rent_arb_pct = None, None

        memo = await asyncio.to_thread(
            generate_due_diligence_memo,
            locality_name=loc_name,
            business_type=btype,
            score=req.score,
            cluster_info=cluster_info,
            features=loc_features,
            google_intel=req.google_intel,
            radius_km=req.radius_km,
            ml_fair_rent=ml_fair_rent,
            rent_arbitrage_pct=rent_arb_pct,
        )
        return {"success": True, "memo": memo}
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("due-diligence failed: %s", e)
        raise HTTPException(status_code=500, detail="Unable to generate due-diligence memo.")


@app.get("/api/ml/predict-rent/{locality_id}", tags=["ML"])
async def predict_locality_rent(locality_id: str):
    """Predict intrinsic fair commercial rent and arbitrage using the trained ML model."""
    if not localities_data:
        raise HTTPException(status_code=503, detail="Data not loaded")
    loc = localities_data.get("localities", {}).get(locality_id)
    if not loc:
        for k, v in localities_data.get("localities", {}).items():
            if (v.get("locality_name") or v.get("name") or "").lower() == locality_id.lower():
                loc = v
                locality_id = k
                break

    if not loc:
        raise HTTPException(status_code=404, detail="Locality not found")

    if not hedonic_predictor or not hedonic_predictor.is_available:
        raise HTTPException(status_code=503, detail="Hedonic rent ML model is not available")

    pred_rent, arb_pct, verdict = hedonic_predictor.predict_fair_rent(loc)
    return {
        "success": True,
        "locality_id": locality_id,
        "locality_name": loc.get("locality_name") or loc.get("name"),
        "actual_rent": loc.get("rent"),
        "rent_quality": loc.get("rent_quality") or ("source_csv" if loc.get("rent_source") == "direct" else "estimated"),
        "ml_fair_rent": pred_rent,
        "arbitrage_pct": arb_pct,
        "arbitrage_verdict": verdict,
        "model_algorithm": hedonic_predictor.algorithm,
        "model_metric_label": "Direct source CSV whole-area R²",
        "model_accuracy": hedonic_predictor.metrics,
        "honest_evaluation": hedonic_predictor.honest_evaluation,
    }


@app.get("/api/ml/personalized", tags=["ML"])
async def get_personalized_recommendations(
    limit: int = Query(5, ge=1, le=50),
    current_user: dict = Depends(get_current_user)
):
    """Get personalized location recommendations based on user history"""
    if not ml_engine:
        raise HTTPException(status_code=503, detail="ML engine not available")

    user_id = current_user["user_id"]

    # Fetch user data
    searches = get_user_searches(user_id, limit=50)
    favorites = get_user_favorites(user_id)

    if not searches and not favorites:
        return {
            "success": True,
            "recommendations": [],
            "message": "Use the app more to get personalized recommendations! Try analyzing a few locations and saving favorites."
        }

    recs = ml_engine.get_personalized_recommendations(
        user_searches=searches,
        user_favorites=favorites,
        limit=limit,
    )

    return {
        "success": True,
        "recommendations": recs,
        "based_on": {
            "searches": len(searches),
            "favorites": len(favorites),
        }
    }


@app.get("/api/ml/status", tags=["ML"])
async def ml_status():
    """Check ML engine status"""
    return {
        "available": ml_engine is not None,
        "features": {
            "clustering": ml_engine.clusterer.is_trained if ml_engine else False,
            "smart_weights": ml_engine.weight_recommender.is_trained if ml_engine else False,
            "personalized": True if ml_engine else False,
            "hedonic_rent": bool(hedonic_predictor and hedonic_predictor.is_available),
        },
        "hedonic_algorithm": hedonic_predictor.algorithm if hedonic_predictor else None,
        "hedonic_error": "Model unavailable" if (hedonic_predictor and hedonic_predictor.load_error) else None,
    }


# ============================================================================
# For development
# ============================================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
    )
