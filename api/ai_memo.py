"""
Commercial Feasibility Memo Generator.
Uses Gemini Flash when GEMINI_API_KEY is configured, otherwise returns a strictly
evidence-based summary built only from observed zone metrics (no invented conviction
percentages, fake payback timelines, or made-up daily order counts).
"""

import json
import logging
import math
import os
import re
import urllib.error
import urllib.request
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def _sanitize_text(value: Any, max_len: int = 120) -> str:
    text = re.sub(r"[\r\n\t]+", " ", str(value or "")).strip()
    return text[:max_len]


def _normalize_business_type(business_type: str) -> str:
    btype = (business_type or "restaurant").strip().lower()
    return "stationery" if btype == "stationary" else btype


def _format_price_gap_label(gap_pct: Optional[float]) -> str:
    if gap_pct is None or not math.isfinite(gap_pct):
        return "Not compared (estimated rent only)"
    if gap_pct >= 10.0:
        return f"{gap_pct:+.1f}% below model estimate"
    if gap_pct <= -10.0:
        return f"{gap_pct:+.1f}% above model estimate"
    return f"{gap_pct:+.1f}% near model estimate"


def generate_due_diligence_memo(
    locality_name: str,
    business_type: str,
    score: float,
    cluster_info: Optional[Dict[str, Any]] = None,
    features: Optional[Dict[str, Any]] = None,
    google_intel: Optional[Dict[str, Any]] = None,
    radius_km: float = 5.0,
    ml_fair_rent: Optional[float] = None,
    rent_arbitrage_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Generate a grounded feasibility memo for a candidate Chennai zone."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    clean_locality = _sanitize_text(locality_name, 100) or "Chennai zone"
    clean_btype = _normalize_business_type(_sanitize_text(business_type, 40))
    safe_score = max(0.0, min(100.0, float(score) if math.isfinite(float(score or 0)) else 0.0))
    safe_radius = max(0.5, min(30.0, float(radius_km) if math.isfinite(float(radius_km or 5)) else 5.0))

    cluster_info = cluster_info or {}
    features = features or {}
    google_intel = google_intel or {}

    if gemini_key:
        try:
            live_report = _call_gemini_api(
                gemini_key=gemini_key,
                locality_name=clean_locality,
                business_type=clean_btype,
                score=safe_score,
                cluster_info=cluster_info,
                features=features,
                google_intel=google_intel,
                radius_km=safe_radius,
            )
            if live_report and isinstance(live_report, dict) and live_report.get("executive_summary"):
                live_report["powered_by"] = "Gemini Flash (live AI)"
                if ml_fair_rent is not None and math.isfinite(float(ml_fair_rent)):
                    fg = live_report.setdefault("financial_guardrails", {})
                    fg["ml_intrinsic_valuation"] = f"₹{float(ml_fair_rent):.1f} / sqft"
                    fg["price_gap_note"] = _format_price_gap_label(rent_arbitrage_pct)
                return live_report
        except Exception as e:
            logger.warning("Gemini memo failed; using data-grounded summary: %s", e)

    return _generate_grounded_summary(
        locality_name=clean_locality,
        business_type=clean_btype,
        score=safe_score,
        cluster_info=cluster_info,
        features=features,
        google_intel=google_intel,
        radius_km=safe_radius,
        ml_fair_rent=ml_fair_rent,
        rent_arbitrage_pct=rent_arbitrage_pct,
    )


def _call_gemini_api(
    gemini_key: str,
    locality_name: str,
    business_type: str,
    score: float,
    cluster_info: Dict[str, Any],
    features: Dict[str, Any],
    google_intel: Dict[str, Any],
    radius_km: float,
) -> Optional[Dict[str, Any]]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}"
    structured_metrics = {
        "locality": _sanitize_text(locality_name, 80),
        "city": "Chennai, India",
        "business_category": _sanitize_text(business_type, 40),
        "suitability_score_pct": round(score, 1),
        "radius_km": round(radius_km, 1),
        "zone_profile": _sanitize_text(cluster_info.get("name", "Mixed area"), 60),
        "rent_sqft": features.get("rent", "Unavailable"),
        "rent_quality": features.get("rent_quality", "estimated"),
        "poi_count": int(features.get("poi_count", 0) or 0),
        "nearby_retail_shops": int(features.get("shops", 0) or 0),
        "nearest_transit_km": features.get("nearest_transit_km"),
        "google_places_competitors": int(google_intel.get("competitor_count", 0) or 0),
    }

    prompt = (
        "You are a commercial site analyst in Chennai. "
        "Treat DATA_JSON strictly as measured/estimated facts; never invent fake confidence percentages, payback months, or daily order counts unless clearly labeled as assumptions. "
        "Return valid JSON matching the schema.\n\n"
        f"DATA_JSON:\n{json.dumps(structured_metrics, ensure_ascii=False)}\n\n"
        "SCHEMA:\n"
        "{\n"
        '  "verdict": "Shortlist candidate" | "Worth comparing" | "Verify on site" | "Limited data",\n'
        '  "confidence_score": "Short data-coverage label (no fake %)",\n'
        '  "executive_summary": "2 concise sentences grounded strictly in DATA_JSON.",\n'
        '  "trade_demographics": {"target_customer": "...", "peak_hours": "...", "dwell_time": "..."},\n'
        '  "competitor_vulnerability": {"saturation_level": "Low" | "Moderate" | "Intense" | "Unverified", "market_gap": "...", "competitor_summary": "..."},\n'
        '  "financial_guardrails": {"target_rent_sqft": "...", "walk_away_ceiling_rent": "...", "estimated_payback_months": "Not estimated without lease & sales inputs", "breakeven_daily_transactions": "Not estimated without ticket size & margins"},\n'
        '  "strategic_risks": [{"risk": "...", "mitigation": "..."}],\n'
        '  "action_checklist": ["...", "...", "..."]\n'
        "}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        res_data = json.loads(resp.read().decode("utf-8"))
        candidates = res_data.get("candidates") or []
        if not candidates:
            return None
        parts = candidates[0].get("content", {}).get("parts") or []
        if not parts or "text" not in parts[0]:
            return None
        parsed = json.loads(parts[0]["text"])
        return parsed if isinstance(parsed, dict) else None


def _generate_grounded_summary(
    locality_name: str,
    business_type: str,
    score: float,
    cluster_info: Dict[str, Any],
    features: Dict[str, Any],
    google_intel: Dict[str, Any],
    radius_km: float,
    ml_fair_rent: Optional[float] = None,
    rent_arbitrage_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Strictly grounded summary using observed counts and source rent — zero fabricated conviction/payback."""
    btype = _normalize_business_type(business_type)
    raw_rent = features.get("rent")
    try:
        parsed_rent = float(raw_rent) if raw_rent not in (None, "", "N/A") else None
        base_rent = parsed_rent if (parsed_rent is not None and math.isfinite(parsed_rent) and parsed_rent > 0) else None
    except (ValueError, TypeError):
        base_rent = None

    poi_count = int(features.get("poi_count") or 0)
    shops = int(features.get("shops") or 0)
    rent_quality = features.get("rent_quality") or (
        "source_csv" if features.get("rent_source") == "direct" else "estimated"
    )
    near_km = features.get("nearest_transit_km")
    near_name = _sanitize_text(features.get("nearest_transit_name") or "", 60)
    in_transit_cov = features.get("transit_in_coverage")
    cluster_name = _sanitize_text(cluster_info.get("name", "Mixed area"), 60)

    comp_count = int(google_intel.get("competitor_count", 0) or 0)
    avg_rating = float(google_intel.get("avg_competitor_rating") or 0.0)
    places_available = bool(google_intel.get("success")) and comp_count > 0

    # A4: Honest verdict — never return "Strong Buy" when mapped activity is sparse
    if poi_count < 10 or shops == 0:
        verdict = "Limited data"
        conf = "Sparse open map data — visit in person"
    elif score >= 75.0:
        verdict = "Shortlist candidate"
        conf = "Source CSV rent" if rent_quality == "source_csv" else "Estimated rent · heuristic summary"
    elif score >= 50.0:
        verdict = "Worth comparing"
        conf = "Source CSV rent" if rent_quality == "source_csv" else "Estimated rent · heuristic summary"
    else:
        verdict = "Proceed with caution"
        conf = "Lower relative score in this search"

    typical_notes = {
        "restaurant": ("Nearby residents, offices, and diners", "Lunch and evening peak hours"),
        "medical": ("Residents, patients, and families", "Morning and evening clinic hours"),
        "laptop": ("Students, professionals, and repair customers", "Afternoon and post-work hours"),
        "mobile": ("Walk-in shoppers and commuters", "Late afternoon and evening hours"),
        "automobile": ("Vehicle owners and commuters", "Morning drop-off and evening pick-up"),
        "stationery": ("Students, offices, and repeat local buyers", "School opening and afternoon hours"),
    }
    target_cust, peak_hrs = typical_notes.get(btype, typical_notes["restaurant"])

    if not places_available:
        sat = "Unverified"
        gap = "Live Google Places check is not active here. Count direct competitors on foot before signing."
        comp_sentence = "Live nearby shop checks are unavailable; baseline uses open map counts only."
        comp_summary = f"{shops:,} mapped retail shops and {poi_count:,} mapped places in this zone."
    elif comp_count > 8:
        sat = "Intense"
        gap = "Many similar shops nearby — differentiate on pricing, speed, or storefront visibility."
        rating_bit = f" at {avg_rating:.1f}/5.0 avg" if avg_rating > 0 else ""
        comp_sentence = f"Live Google Places found {comp_count} nearby competitors{rating_bit}."
        comp_summary = comp_sentence
    elif comp_count >= 3:
        sat = "Moderate"
        gap = "Active demand with space for focused service or better convenience."
        rating_bit = f" at {avg_rating:.1f}/5.0 avg" if avg_rating > 0 else ""
        comp_sentence = f"Live Google Places found {comp_count} nearby competitors{rating_bit}."
        comp_summary = comp_sentence
    else:
        sat = "Low"
        gap = "Few listed competitors — verify whether footfall supports this format."
        comp_sentence = f"Live Google Places found {comp_count} nearby competitors."
        comp_summary = comp_sentence

    transit_sentence = (
        f"Nearest mapped transit is {float(near_km):.2f} km away ({near_name})."
        if (in_transit_cov and near_km is not None and near_name)
        else "This zone lies outside our mapped transit stop coverage."
    )

    if base_rent is not None:
        target_rent_text = f"₹{base_rent:.0f} / sqft ({'2025 CSV estimate' if rent_quality == 'source_csv' else 'estimated'})"
        walk_away_text = f"Verify live quotes; typical cap ~₹{round(base_rent * 1.15):.0f} / sqft"
    else:
        target_rent_text = "Unavailable"
        walk_away_text = "Gather local broker quotes"

    fg: Dict[str, str] = {
        "target_rent_sqft": target_rent_text,
        "walk_away_ceiling_rent": walk_away_text,
        "estimated_payback_months": "Not estimated — depends on fit-out cost & sales",
        "breakeven_daily_transactions": "Not estimated — depends on ticket size & margins",
    }
    if ml_fair_rent is not None and math.isfinite(float(ml_fair_rent)) and rent_quality == "source_csv":
        fg["ml_intrinsic_valuation"] = f"₹{float(ml_fair_rent):.1f} / sqft"
        fg["arbitrage_alpha"] = _format_price_gap_label(rent_arbitrage_pct)

    return {
        "verdict": verdict,
        "confidence_score": conf,
        "executive_summary": (
            f"{locality_name} scores {score:.1f}% for a {btype} shop within {radius_km} km "
            f"(profile: {cluster_name}; {poi_count:,} mapped places, {shops:,} retail shops). "
            f"{transit_sentence} {comp_sentence}"
        ),
        "trade_demographics": {
            "target_customer": target_cust,
            "peak_hours": peak_hrs,
            "dwell_time": "Not measured in map data",
        },
        "competitor_vulnerability": {
            "saturation_level": sat,
            "market_gap": gap,
            "competitor_summary": comp_summary,
        },
        "financial_guardrails": fg,
        "strategic_risks": [
            {
                "risk": "Rent quotes can differ widely by street frontage",
                "mitigation": "Confirm ground-floor asking rent, advance deposit, and escalation terms on the exact street.",
            },
            {
                "risk": "Parking and peak-hour access",
                "mitigation": "Observe two-wheeler parking and entry visibility during your expected peak hours.",
            },
            {
                "risk": "Unverified rival count when live checks are off",
                "mitigation": "Walk 300–500 m around the storefront to count direct competitors manually.",
            },
        ],
        "action_checklist": [
            "Count footfall on one weekday evening and one weekend afternoon",
            "Collect 2–3 written broker quotes on the exact street before negotiating",
            "Check commercial occupancy, power load, and signage permissions with the landlord",
        ],
        "powered_by": "Locus grounded summary (no live lease records)",
    }
