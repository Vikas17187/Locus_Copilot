import asyncio
import math
import uuid
from pathlib import Path

import httpx
import pytest


@pytest.fixture(scope="module")
def isolated_env(tmp_path_factory):
    """Run all API contract tests against an isolated temp SQLite DB with mocked external calls."""
    mp = pytest.MonkeyPatch()
    tmp_db = tmp_path_factory.mktemp("locus_test") / "test_locus.db"

    mp.delenv("DATABASE_URL", raising=False)
    mp.delenv("POSTGRES_URL", raising=False)
    mp.delenv("STORAGE_URL", raising=False)
    mp.delenv("NEON_URL", raising=False)
    mp.delenv("GEMINI_API_KEY", raising=False)
    mp.setenv("LOCUS_SECRET_KEY", "test_secret_key_for_pytest_suite_32bytes_min")
    mp.setenv("LOCUS_ADMIN_EMAIL", "admin@test.local")
    mp.setenv("LOCUS_ADMIN_PASSWORD", "TestAdminPass123!")

    import api.database as db_mod
    import api.firestore_db as fs_mod
    import api.index as idx_mod

    mp.setattr(db_mod, "DB_PATH", tmp_db)
    mp.setattr(fs_mod, "API_KEY", "")
    mp.setattr(fs_mod, "PROJECT_ID", "")
    mp.setattr(
        idx_mod,
        "fetch_live_competitors_and_footfall",
        lambda lat, lon, radius_km=3.0, business_type="restaurant": {
            "success": False,
            "source": "mocked_offline",
            "competitor_count": 0,
            "avg_competitor_rating": 0.0,
            "top_competitors": [],
        },
    )

    db_mod.init_database()
    idx_mod._RATE_BUCKETS.clear()
    yield {"app": idx_mod.app, "idx": idx_mod, "db": db_mod, "fs": fs_mod}
    mp.undo()


def request(app, method: str, path: str, payload=None, headers=None):
    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, json=payload, headers=headers)

    return asyncio.run(_run())


def _login(app, email: str, password: str):
    res = request(app, "POST", "/api/auth/login", {"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["token"], res.json()["user"]


def test_health_contract(isolated_env):
    res = request(isolated_env["app"], "GET", "/health")
    assert res.status_code == 200
    payload = res.json()
    assert payload["status"] == "healthy"
    assert "service" in payload
    assert payload["data_loaded"] is True


def test_analyze_contract_and_breakdown_alignment(isolated_env):
    body = {
        "reference_lat": 13.0062,
        "reference_lon": 80.2433,
        "search_radius_km": 5.0,
        "weights": {"rent": 0.25, "crowd": 0.25, "competition": 0.25, "accessibility": 0.25},
        "business_type": "restaurant",
        "limit": 5,
    }
    res = request(isolated_env["app"], "POST", "/api/analyze", body)
    assert res.status_code == 200
    payload = res.json()
    assert payload["success"] is True
    assert len(payload["results"]) > 0

    top = payload["results"][0]
    for key in ["id", "name", "locality_name", "lat", "lon", "score", "score_percent", "breakdown", "features", "constraint_details"]:
        assert key in top
    assert "blended_rent" in top["features"]
    assert "rent_label" in top["features"]

    # Breakdown percentages must sum cleanly to score_percent (no 100% vs 74% gap)
    bd_pct = sum(top["breakdown"].values()) * 100.0
    assert math.isclose(bd_pct, top["score_percent"], abs_tol=0.6)
    assert top["score_percent"] < 100.0 or len(payload["results"]) == 1

    # No "UNDERPICED" typo
    if top["arbitrage_verdict"]:
        assert top["arbitrage_verdict"] != "UNDERPICED"


def test_analyze_rejects_negative_weights_and_invalid_coords(isolated_env):
    app = isolated_env["app"]
    bad_weights = {
        "reference_lat": 13.04,
        "reference_lon": 80.23,
        "search_radius_km": 5.0,
        "weights": {"rent": -1.0, "crowd": 2.0, "competition": 0.0, "accessibility": 0.0},
    }
    assert request(app, "POST", "/api/analyze", bad_weights).status_code == 422

    bad_lat = {
        "reference_lat": 120.0,
        "reference_lon": 80.23,
        "search_radius_km": 5.0,
        "weights": {"rent": 0.25, "crowd": 0.25, "competition": 0.25, "accessibility": 0.25},
    }
    assert request(app, "POST", "/api/analyze", bad_lat).status_code == 422


def test_stationary_normalizes_to_stationery(isolated_env):
    app = isolated_env["app"]
    base = {
        "reference_lat": 13.0418,
        "reference_lon": 80.2341,
        "search_radius_km": 3.0,
        "weights": {"rent": 0.25, "crowd": 0.25, "competition": 0.25, "accessibility": 0.25},
        "limit": 3,
    }
    r1 = request(app, "POST", "/api/analyze", {**base, "business_type": "stationary"}).json()
    r2 = request(app, "POST", "/api/analyze", {**base, "business_type": "stationery"}).json()
    assert r1["results"][0]["id"] == r2["results"][0]["id"]
    assert r1["results"][0]["score_percent"] == r2["results"][0]["score_percent"]
    assert r1["results"][0]["features"]["rent"] == r2["results"][0]["features"]["rent"]


def test_register_accepts_long_passphrase_and_rejects_bad_email(isolated_env):
    app = isolated_env["app"]
    email = f"pass_{uuid.uuid4().hex[:8]}@example.com"
    res = request(app, "POST", "/api/auth/register", {
        "email": email,
        "password": "a-very-strong-28-char-pass!",
        "full_name": "Passphrase User",
    })
    assert res.status_code == 200
    assert res.json()["success"] is True

    bad_email = request(app, "POST", "/api/auth/register", {
        "email": "not-an-email",
        "password": "validPassword1",
        "full_name": "Bad Email",
    })
    assert bad_email.status_code == 422


def test_contact_get_requires_admin_auth(isolated_env):
    app = isolated_env["app"]
    post_res = request(app, "POST", "/api/contact", {
        "name": "Audit Tester",
        "email": "auditor@example.com",
        "subject": "Isolated Contract Test",
        "message": "Testing contact submission and admin-only retrieval.",
    })
    assert post_res.status_code == 200

    # Unauthenticated GET /api/contact must be rejected
    assert request(app, "GET", "/api/contact").status_code == 401

    # Non-admin GET /api/contact must return 403
    user_token, _ = _login(app, "demo@locuscopilot.com", "demo123")
    assert request(app, "GET", "/api/contact", headers={"Authorization": f"Bearer {user_token}"}).status_code == 403

    # Admin GET /api/contact succeeds and includes submitted message
    admin_token, _ = _login(app, "admin@test.local", "TestAdminPass123!")
    admin_res = request(app, "GET", "/api/contact?limit=10", headers={"Authorization": f"Bearer {admin_token}"})
    assert admin_res.status_code == 200
    msgs = admin_res.json()["messages"]
    assert any(m["name"] == "Audit Tester" for m in msgs)


def test_jwt_revocation_on_deactivation_and_admin_self_protect(isolated_env):
    app = isolated_env["app"]
    admin_token, admin_user = _login(app, "admin@test.local", "TestAdminPass123!")
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    # Self-deactivation blocked
    assert request(app, "POST", f"/api/admin/users/{admin_user['id']}/deactivate", headers=admin_headers).status_code == 400

    # Create disposable user, login, deactivate, verify old JWT immediately rejected
    u_email = f"revoke_{uuid.uuid4().hex[:8]}@example.com"
    assert request(app, "POST", "/api/auth/register", {"email": u_email, "password": "password123", "full_name": "Temp"}).status_code == 200
    u_token, u_obj = _login(app, u_email, "password123")
    u_headers = {"Authorization": f"Bearer {u_token}"}
    assert request(app, "GET", "/api/user/profile", headers=u_headers).status_code == 200

    assert request(app, "POST", f"/api/admin/users/{u_obj['id']}/deactivate", headers=admin_headers).status_code == 200
    assert request(app, "GET", "/api/user/profile", headers=u_headers).status_code == 401


def test_firestore_remove_favorite_rejects_unsafe_id_and_missing_user(isolated_env):
    fs = isolated_env["fs"]
    assert fs.firestore_remove_favorite("../users/1", user_id=1) is False
    assert fs.firestore_remove_favorite("validDocId123", user_id=None) is False


def test_ai_due_diligence_honest_offline_places_copy(isolated_env):
    app = isolated_env["app"]
    res = request(app, "POST", "/api/ai/due-diligence", {
        "locality_name": "Velachery",
        "business_type": "restaurant",
        "score": 65.0,
        "radius_km": 5.0,
    })
    assert res.status_code == 200
    memo = res.json()["memo"]
    assert "0 verified spots at 0.0/5.0 avg indicates validated demand" not in memo["executive_summary"]
    assert memo["competitor_vulnerability"]["saturation_level"] == "Unverified"


def test_ml_clusters_and_predict_rent_503_guard(isolated_env):
    app = isolated_env["app"]
    idx = isolated_env["idx"]

    cmap = request(app, "GET", "/api/ml/clusters/map")
    assert cmap.status_code == 200
    locs = cmap.json()["localities"]
    assert len(locs) > 100
    loc_id = locs[0]["id"]

    pred = request(app, "GET", f"/api/ml/predict-rent/{loc_id}")
    assert pred.status_code == 200
    assert pred.json()["arbitrage_verdict"] != "UNDERPICED"

    # Guard when localities_data is None
    orig = idx.localities_data
    try:
        idx.localities_data = None
        assert request(app, "GET", f"/api/ml/predict-rent/{loc_id}").status_code == 503
    finally:
        idx.localities_data = orig


def test_integrity_errors_tuple_is_valid_exception_classes(isolated_env):
    db = isolated_env["db"]
    assert isinstance(db.INTEGRITY_ERRORS, tuple)
    assert all(isinstance(cls, type) and issubclass(cls, BaseException) for cls in db.INTEGRITY_ERRORS)


def test_slim_localities_and_no_cold_start_ml_imports(isolated_env):
    import sys
    res = request(isolated_env["app"], "GET", "/api/localities")
    assert res.status_code == 200
    payload = res.json()
    assert payload["count"] > 4000
    sample = payload["localities"][0]
    assert set(sample.keys()) == {"id", "name", "sublabel", "lat", "lon"}
    assert "business_types" not in sample
    assert "pandas" not in sys.modules
    assert "sklearn" not in sys.modules


def test_analyze_decouples_places_and_includes_trust_fields(isolated_env):
    app = isolated_env["app"]
    res = request(app, "POST", "/api/analyze", {
        "reference_lat": 13.0418,
        "reference_lon": 80.2341,
        "search_radius_km": 5.0,
        "weights": {"rent": 0.2, "crowd": 0.45, "competition": 0.15, "accessibility": 0.2},
        "business_type": "restaurant",
        "limit": 5,
    })
    assert res.status_code == 200
    payload = res.json()
    assert payload["live_google_intelligence"] is None
    assert "transit_within_2km_percent" in payload["data_quality"]
    assert "rent_direct_benchmark_count" in payload["data_quality"]

    top = payload["results"][0]
    assert top["why_summary"]
    assert len(top["hex_boundary"]) >= 6
    assert top["features"]["rent_quality"] in ("source_csv", "estimated")
    assert top["features"]["nearest_transit_km"] is not None

    # Decoupled endpoint responds cleanly
    places_res = request(app, "GET", "/api/places/intel?lat=13.0418&lon=80.2341&radius_km=3&business_type=restaurant")
    assert places_res.status_code == 200
    assert places_res.json()["source"] == "mocked_offline"


def test_kv_cache_roundtrip_and_predict_rent_honest_label(isolated_env):
    db = isolated_env["db"]
    assert db.set_kv_cache("test_key_v1", {"success": True, "value": 42}, ttl_seconds=60) is True
    assert db.get_kv_cache("test_key_v1") == {"success": True, "value": 42}
    assert db.set_kv_cache("test_expired_v1", {"stale": True}, ttl_seconds=-1) is True
    assert db.get_kv_cache("test_expired_v1") is None

    cmap = request(isolated_env["app"], "GET", "/api/ml/clusters/map").json()["localities"]
    loc_id = cmap[0]["id"]
    pred = request(isolated_env["app"], "GET", f"/api/ml/predict-rent/{loc_id}").json()
    assert pred["model_metric_label"] == "Direct source CSV whole-area R²"
    assert "direct_only_group_area_cv" in pred["honest_evaluation"]
    assert pred["rent_quality"] in ("source_csv", "estimated")


def test_audit_s3_s6_s7_and_f9_fixes(isolated_env):
    app = isolated_env["app"]
    idx = isolated_env["idx"]

    # S6: Security headers present
    h_res = request(app, "GET", "/health")
    assert h_res.headers.get("x-frame-options") == "DENY"
    assert h_res.headers.get("x-content-type-options") == "nosniff"
    assert h_res.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    # L2: Cache-Control on immutable zone list
    loc_res = request(app, "GET", "/api/localities")
    assert "max-age=3600" in loc_res.headers.get("cache-control", "")

    # S7: Reject <8 char passwords on register
    short_pw = request(app, "POST", "/api/auth/register", {
        "email": f"short_{uuid.uuid4().hex[:6]}@example.com",
        "password": "short7!",
        "full_name": "Short PW",
    })
    assert short_pw.status_code == 422

    # S3: Fail closed when user missing or DB raises
    tok, user = _login(app, "demo@locuscopilot.com", "demo123")
    headers = {"Authorization": f"Bearer {tok}"}
    orig_get_user = idx.get_user_by_id
    try:
        idx.get_user_by_id = lambda uid: None
        assert request(app, "GET", "/api/user/profile", headers=headers).status_code == 401

        def _boom(uid):
            raise RuntimeError("DB offline")
        idx.get_user_by_id = _boom
        assert request(app, "GET", "/api/user/profile", headers=headers).status_code == 503
    finally:
        idx.get_user_by_id = orig_get_user

    # F9: Preset delete + favorite dedupe
    assert request(app, "POST", "/api/user/preferences", {
        "preference_name": "Delete Me",
        "weights": {"rent": 0.4, "crowd": 0.2, "competition": 0.2, "accessibility": 0.2},
        "business_type": "restaurant",
        "search_radius": 5.0,
    }, headers=headers).status_code == 200
    prefs = request(app, "GET", "/api/user/preferences", headers=headers).json()["preferences"]
    target_pref = next(p for p in prefs if p["preference_name"] == "Delete Me")
    assert request(app, "DELETE", f"/api/user/preferences/{target_pref['id']}", headers=headers).status_code == 200

    fav_body = {
        "location_id": "test_hex_dedupe_1",
        "location_name": "T Nagar",
        "latitude": 13.0418,
        "longitude": 80.2341,
        "notes": "first",
    }
    f1 = request(app, "POST", "/api/user/favorites", fav_body, headers=headers).json()
    f2 = request(app, "POST", "/api/user/favorites", fav_body, headers=headers).json()
    assert f1["already_saved"] is False
    assert f2["already_saved"] is True


def test_audit_accuracy_a1_a2_a3_a4_a6_a7(isolated_env):
    app = isolated_env["app"]
    idx = isolated_env["idx"]

    # A1: 100% rent weight around T Nagar yields meaningful nonzero rent scores
    rent_res = request(app, "POST", "/api/analyze", {
        "reference_lat": 13.0418,
        "reference_lon": 80.2341,
        "search_radius_km": 5.0,
        "weights": {"rent": 1.0, "crowd": 0.0, "competition": 0.0, "accessibility": 0.0},
        "business_type": "restaurant",
        "limit": 20,
    }).json()["results"]
    assert sum(1 for r in rent_res if r["breakdown"]["rent"] > 0) >= 15

    # A2: Exact source CSV rent for T Nagar (120, zero multipliers)
    tn = next(v for v in idx.localities_data["localities"].values() if (v.get("locality_name") or "").lower() == "t nagar" and v.get("rent_source") == "direct")
    assert tn["rent"] == 120.0
    assert tn["rent_retail"] == 120.0
    assert tn["rent_quality"] == "source_csv"

    # A3: Top 10 default scores have real spread (no 92-94% compression)
    def_res = request(app, "POST", "/api/analyze", {
        "reference_lat": 13.0418,
        "reference_lon": 80.2341,
        "search_radius_km": 5.0,
        "weights": {"rent": 0.2, "crowd": 0.45, "competition": 0.15, "accessibility": 0.2},
        "business_type": "restaurant",
        "limit": 10,
    }).json()["results"]
    scores = [r["score_percent"] for r in def_res]
    assert (max(scores) - min(scores)) >= 5.0

    # A4: Sparse zone with score=100 must NOT return Strong Buy / 91% conviction
    memo = idx.generate_due_diligence_memo("Empty Outskirt", "restaurant", 100.0, {}, {"poi_count": 4, "shops": 0, "rent": 40}, {}, 5.0, None, None)
    assert memo["verdict"] == "Limited data"
    assert "Conviction" not in memo["confidence_score"]

    # A6: Estimated rows must not carry ML price-gap verdicts
    est_row = next(v for v in idx.localities_data["localities"].values() if v.get("rent_source") != "direct")
    pred_est = idx.scoring_engine.precomputed_predictions.get(est_row["id"])
    assert pred_est is None

    # A7: Out-of-coverage transit zones mark nearest_transit_km as None
    out_cov = next(v for v in idx.localities_data["localities"].values() if not v.get("transit_in_coverage"))
    assert out_cov["nearest_transit_km"] is None
    assert out_cov["accessibility_normalized"] is None


def test_places_quota_lock_does_not_deadlock(isolated_env):
    import api.google_maps as gm
    allowed, count = gm._reserve_daily_quota()
    assert isinstance(allowed, bool)
    assert count >= 1
