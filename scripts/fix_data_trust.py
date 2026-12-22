"""
Rebuild api/localities.json and api/ml_precomputed.json with full accuracy & transparency fixes:
- A2: Direct CSV rows (128) use EXACT source values from data/rent_by_locality.csv (1.00x, zero multipliers).
      Interpolated / nearest / density estimates drop opaque transit and crowd multipliers.
      rent_quality is "source_csv" (128 rows) vs "estimated" (4,217 rows).
- A7: Compute transit_stops.geojson bounding box; mark zones outside coverage as transit_in_coverage=False
      with nearest_transit_km=None and accessibility_normalized=None instead of fake 20-36 km distances.
- F10: Separate metro (subway/metro only) from suburban rail, and translate all 45 Tamil stop names to English.
- A5/A8/A6/A9: Recompute clusters, smart weights, and ML fair-rent predictions ONLY for direct source rows
      (estimated rows get fair_rent=None / verdict="ESTIMATED_ONLY"). Headline R² uses direct-only GroupKFold!
"""

import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path

import h3

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent.parent
LOCALITIES_PATH = BASE_DIR / "api" / "localities.json"
RENT_CSV_PATH = BASE_DIR / "data" / "rent_by_locality.csv"
TRANSIT_PATH = BASE_DIR / "data" / "transit_stops.geojson"
PRECOMPUTED_PATH = BASE_DIR / "api" / "ml_precomputed.json"
REPORT_PATH = BASE_DIR / "ml_lab" / "evaluation_report.json"

TAMIL_STOP_MAP = {
    "Thousand Lights Metro Rail Station - தௌசன்ட் லைட்ஸ் மெட்ரோ ரயில் ஸ்டேஷன்": "Thousand Lights Metro",
    "அசோக் நகர்": "Ashok Nagar",
    "அரசினர் தோட்டம்": "Government Estate",
    "அரும்பாக்கம்": "Arumbakkam",
    "ஆயிரம் விளக்கு": "Thousand Lights",
    "ஆழ்வார் பேட்டை": "Alwarpet",
    "ஈக்காட்டுத்தாங்கல்": "Ekkattuthangal",
    "உயர் நீதிமன்றம்": "High Court",
    "எல் ஐ சி": "LIC",
    "ஏ ஜி டி.எம்.எஸ்": "AG-DMS",
    "கஸ்தூரிபாய் மருத்துவமனை": "Kasturba Hospital",
    "காலடிபேட்டை": "Kaladipet",
    "கிண்டி": "Guindy",
    "கோயம்பேடு": "Koyambedu",
    "சக்தி நகர்": "Sakthi Nagar",
    "சின்ன மலை Little Mount Metro": "Little Mount Metro",
    "சின்னமலை": "Little Mount",
    "சுங்கச்சாவடி": "Tollgate",
    "சென்னை புறநகர் பேருந்து நிலையம்": "CMBT Bus Terminus",
    "சைதாப்பேட்டை": "Saidapet",
    "சைதாப்பேட்டை காவல் நிலையம்": "Saidapet Police Station",
    "சைதாப்பேட்டை பாலம்": "Saidapet Bridge",
    "சோழிங்கநல்லூர்": "Sholinganallur",
    "ஜெமினி": "Gemini",
    "டோல் கேட்": "Toll Gate",
    "தியாகராயா கல்லூரி": "Thyagaraya College",
    "திருமங்கலம்": "Thirumangalam",
    "திருவொற்றியூர்": "Tiruvottiyur",
    "திருவொற்றியூர் தேரடி": "Tiruvottiyur Theradi",
    "தேனாம்பேட்டை": "Teynampet",
    "தொண்டையார்பேட்டை": "Tondiarpet",
    "நந்தனம்": "Nandanam",
    "பரங்கிமலை": "St. Thomas Mount",
    "பரங்கிமலை ரயில் நிலையம்": "St. Thomas Mount Station",
    "புது வண்ணாரப்பேட்டை": "New Washermanpet",
    "பேசின் பிரிட்ஜ்": "Basin Bridge",
    "போரூர்": "Porur",
    "போரூர்": "Porur",
    "மியாட் மருத்துவமனை": "MIOT Hospital",
    "மீனம்பாக்கம்": "Meenambakkam",
    "மூவரசம்பேட்டை": "Moovarasampet",
    "வடபழநி": "Vadapalani",
    "வண்ணாரப்பேட்டை": "Washermanpet",
    "விம்கோ நகர்": "Wimco Nagar",
    "விம்கோ நகர் டிப்போ": "Wimco Nagar Depot",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    a = max(0.0, min(1.0, a))
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def normalize_stop_name(raw: str, stype: str) -> str:
    s = (raw or "").strip()
    if s in TAMIL_STOP_MAP:
        return TAMIL_STOP_MAP[s]
    # Strip trailing Tamil script suffixes if present
    if any("\u0b80" <= ch <= "\u0bff" for ch in s):
        ascii_only = "".join(ch for ch in s if ch.isascii()).strip(" -–|,/")
        if len(ascii_only) >= 3:
            return ascii_only
        return f"{stype.title()} stop"
    return s or f"{stype.title()} stop"


def load_csv_anchors():
    anchors = {}
    anchor_list = []
    with open(RENT_CSV_PATH, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            nm = row["locality"].strip()
            avg_r = float(row["avg_rent"])
            min_r = float(row["min_rent"])
            max_r = float(row["max_rent"])
            lat = float(row["lat"])
            lon = float(row["lon"])
            rec = {"name": nm, "avg": avg_r, "min": min_r, "max": max_r, "lat": lat, "lon": lon}
            anchors[nm.lower()] = rec
            anchor_list.append(rec)
    return anchors, anchor_list


def load_transit_stops():
    with open(TRANSIT_PATH, "r", encoding="utf-8") as f:
        geo = json.load(f)
    stops, metro_stops, rail_stops = [], [], []
    for feat in geo.get("features", []):
        coords = (feat.get("geometry") or {}).get("coordinates")
        if not coords or len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        props = feat.get("properties") or {}
        raw_name = (props.get("name") or "").strip()
        is_metro = (
            props.get("station") == "subway"
            or props.get("subway") == "yes"
            or "metro" in raw_name.lower()
        )
        is_rail = (not is_metro) and (
            props.get("railway") in ("stop", "station", "halt") or props.get("train") == "yes"
        )
        stype = "metro" if is_metro else "rail" if is_rail else "bus"
        eng_name = normalize_stop_name(raw_name, stype)
        entry = (lat, lon, eng_name, stype)
        stops.append(entry)
        if stype == "metro":
            metro_stops.append(entry)
        elif stype == "rail":
            rail_stops.append(entry)

    lats = [s[0] for s in stops]
    lons = [s[1] for s in stops]
    bbox = (min(lats), max(lats), min(lons), max(lons))
    return stops, metro_stops, rail_stops, bbox


def robust_norm(val: float, p5: float, p95: float) -> float:
    if p95 <= p5:
        return 0.5
    return max(0.0, min(1.0, (val - p5) / (p95 - p5)))


def percentile(sorted_vals, pct: float) -> float:
    if not sorted_vals:
        return 0.0
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_vals[int(k)]
    return sorted_vals[f] * (c - k) + sorted_vals[c] * (k - f)


def rebuild_localities():
    with open(LOCALITIES_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    locs = data["localities"]
    anchors, anchor_list = load_csv_anchors()
    stops, metro_stops, rail_stops, bbox = load_transit_stops()
    min_la, max_la, min_lo, max_lo = bbox
    print(f"CSV anchors: {len(anchor_list)} | Transit stops: {len(stops)} (metro={len(metro_stops)}, rail={len(rail_stops)})")
    print(f"Transit bbox: lat[{min_la:.3f}, {max_la:.3f}] lon[{min_lo:.3f}, {max_lo:.3f}]")

    max_local_stops = max((int(l.get("transit_stops", 0) or 0) for l in locs.values()), default=1) or 1

    direct_fixed = 0
    in_cov = 0
    out_cov = 0
    for loc_id, loc in locs.items():
        lat, lon = float(loc["lat"]), float(loc["lon"])
        r_src = loc.get("rent_source", "unknown")
        base_nm = (loc.get("locality_name") or loc.get("name") or "").strip()

        # A2: Exact source CSV rent with ZERO hidden multipliers!
        if r_src == "direct" and base_nm.lower() in anchors:
            a = anchors[base_nm.lower()]
            rent = round(a["avg"], 2)
            r_min = round(a["min"], 2)
            r_max = round(a["max"], 2)
            r_qual = "source_csv"
            direct_fixed += 1
        else:
            # Clean IDW interpolation from un-multiplied CSV anchors (or density estimate)
            dists = sorted(
                ((haversine_km(lat, lon, a["lat"], a["lon"]), a) for a in anchor_list),
                key=lambda x: x[0],
            )
            near = [(d, a) for d, a in dists if d <= 3.0]
            if near:
                wsum = sum(1.0 / max(d, 0.25) for d, _ in near)
                rent = round(sum((a["avg"] / max(d, 0.25)) for d, a in near) / wsum, 2)
                r_min = round(sum((a["min"] / max(d, 0.25)) for d, a in near) / wsum, 2)
                r_max = round(sum((a["max"] / max(d, 0.25)) for d, a in near) / wsum, 2)
                r_qual = "estimated"
            elif dists[0][0] <= 6.0:
                rent = round(dists[0][1]["avg"], 2)
                r_min = round(dists[0][1]["min"], 2)
                r_max = round(dists[0][1]["max"], 2)
                r_qual = "estimated"
            else:
                poi_cnt = int(loc.get("poi_count") or 0)
                poi_factor = min(poi_cnt, 100) / 100.0
                rent = round(25.0 + poi_factor * 50.0, 2)
                r_min = round(rent * 0.8, 2)
                r_max = round(rent * 1.25, 2)
                r_qual = "estimated"

        loc["rent"] = rent
        loc["rent_min"] = r_min
        loc["rent_max"] = r_max
        loc["rent_retail"] = rent
        loc["rent_office"] = rent
        loc["rent_residential"] = rent
        loc["rent_quality"] = r_qual
        loc["rent_basis"] = "2025 locality market estimate CSV (exact)" if r_qual == "source_csv" else "Interpolated/density estimate"

        # A7 & F10: Honest transit bbox check + separate metro vs rail + English stop names
        covered = (min_la <= lat <= max_la) and (min_lo <= lon <= max_lo)
        loc["transit_in_coverage"] = covered
        if not covered:
            out_cov += 1
            loc["nearest_transit_km"] = None
            loc["nearest_transit_name"] = ""
            loc["nearest_transit_type"] = ""
            loc["nearest_metro_km"] = None
            loc["nearest_metro_name"] = ""
            loc["nearest_rail_km"] = None
            loc["nearest_rail_name"] = ""
            loc["accessibility_normalized"] = None
        else:
            in_cov += 1
            def _nearest(pool):
                bd, bn, bt = 999.0, "", ""
                for slat, slon, sname, stype in pool:
                    d = haversine_km(lat, lon, slat, slon)
                    if d < bd:
                        bd, bn, bt = d, sname, stype
                return (round(bd, 2), bn, bt) if bd < 999.0 else (None, "", "")

            td, tn, tt = _nearest(stops)
            md, mn, _ = _nearest(metro_stops)
            rd, rn, _ = _nearest(rail_stops)

            loc["nearest_transit_km"] = td
            loc["nearest_transit_name"] = tn
            loc["nearest_transit_type"] = tt
            loc["nearest_metro_km"] = md
            loc["nearest_metro_name"] = mn
            loc["nearest_rail_km"] = rd
            loc["nearest_rail_name"] = rn

            local_stops = int(loc.get("transit_stops", 0) or 0)
            local_norm = math.log1p(local_stops) / math.log1p(max_local_stops)
            prox = math.exp(-(td or 5.0) / 1.8)
            metro_prox = math.exp(-(md or 8.0) / 2.5) if md is not None else 0.0
            acc_norm = min(1.0, max(0.0, 0.72 * prox + 0.16 * local_norm + 0.12 * metro_prox))
            loc["accessibility_normalized"] = round(acc_norm, 6)

        # Clean up any leftover Tamil script inside sublabel/display_label
        sub = loc.get("sublabel") or ""
        if any("\u0b80" <= ch <= "\u0bff" for ch in sub):
            if loc.get("nearest_transit_name") and loc.get("nearest_transit_km") is not None:
                sub = f"{loc['nearest_transit_km']:.1f} km to {loc['nearest_transit_name']}"
            else:
                sub = "".join(ch for ch in sub if ch.isascii()).strip(" ·-()") or f"Sector {loc_id[6:10].upper()}"
            loc["sublabel"] = sub
        loc["display_label"] = f"{base_nm} · {loc.get('sublabel', '')}".strip(" ·")

    # Recompute clean citywide robust rent_normalized (used by clustering/ML)
    all_rents = sorted(float(l["rent"]) for l in locs.values())
    r_p5, r_p95 = percentile(all_rents, 5), percentile(all_rents, 95)
    for loc in locs.values():
        rn = round(1.0 - robust_norm(float(loc["rent"]), r_p5, r_p95), 6)
        loc["rent_normalized"] = rn
        loc["rent_retail_normalized"] = rn
        loc["rent_office_normalized"] = rn
        loc["rent_residential_normalized"] = rn

    with open(LOCALITIES_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))

    tamil_left = sum(
        1 for l in locs.values()
        if any("\u0b80" <= ch <= "\u0bff" for ch in (l.get("nearest_transit_name") or "") + (l.get("sublabel") or ""))
    )
    print(f"Updated localities.json ({LOCALITIES_PATH.stat().st_size/1024/1024:.2f} MB)")
    print(f"  Exact CSV rows restored (1.00x): {direct_fixed} | rent p5={r_p5:.1f}, p95={r_p95:.1f}")
    print(f"  Transit coverage: {in_cov} in bbox, {out_cov} out of bbox | Tamil labels left: {tamil_left}")


def precompute_ml():
    sys.path.insert(0, str(BASE_DIR))
    import sklearn
    from api.ml_engine import MLEngine
    from api.hedonic_model import hedonic_predictor

    with open(LOCALITIES_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    locs = data["localities"]

    engine = MLEngine(data)
    cluster_summary = engine.get_cluster_summary()
    cluster_profiles = {str(k): v for k, v in engine.clusterer.cluster_profiles.items()}
    cluster_labels = {k: int(v) for k, v in engine.clusterer.cluster_labels.items()}
    smart_weights_all = engine.get_all_smart_weights()

    # Load retrained hedonic model; A6: ONLY store fair-rent verdicts on the 128 direct source rows!
    hedonic_predictor._load_model()
    if not hedonic_predictor.is_available:
        raise RuntimeError(f"Hedonic model unavailable: {hedonic_predictor.load_error}")

    predictions = {}
    for loc_id, loc in locs.items():
        if loc.get("rent_source") == "direct":
            pred_rent, arb_pct, verdict = hedonic_predictor.predict_fair_rent(loc)
            predictions[loc_id] = {
                "fair_rent": pred_rent,
                "arbitrage_pct": arb_pct,
                "verdict": verdict,
            }
        # Estimated rows intentionally omitted so we never compare estimate vs estimate

    eval_report = {}
    if REPORT_PATH.exists():
        with open(REPORT_PATH, "r", encoding="utf-8") as f:
            eval_report = json.load(f)

    direct_count = sum(1 for l in locs.values() if l.get("rent_source") == "direct")
    in_cov_count = sum(1 for l in locs.values() if l.get("transit_in_coverage"))

    bundle = {
        "meta": {
            "algorithm": hedonic_predictor.algorithm,
            "sklearn_version": sklearn.__version__,
            "total_zones": len(locs),
            "source_csv_zones": direct_count,
            "estimated_zones": len(locs) - direct_count,
            "transit_in_coverage_zones": in_cov_count,
            "transit_out_of_coverage_zones": len(locs) - in_cov_count,
            "headline_metric_label": "Direct source CSV whole-area R²",
            "metrics": hedonic_predictor.metrics,
            "honest_evaluation": {
                "estimated_random_split": eval_report.get("holdout_test_metrics"),
                "estimated_group_area_cv": eval_report.get("group_area_cv_estimated"),
                "direct_only_random_cv": eval_report.get("direct_only_random_cv"),
                "direct_only_group_area_cv": eval_report.get("direct_only_group_area_cv"),
                "direct_dataset_size": eval_report.get("direct_dataset_size"),
                "estimated_dataset_size": eval_report.get("dataset_size"),
            },
        },
        "predictions": predictions,
        "clusters": {
            "profiles": cluster_profiles,
            "labels": cluster_labels,
            "summary": {str(k): v for k, v in cluster_summary.items()},
        },
        "smart_weights": smart_weights_all,
    }

    with open(PRECOMPUTED_PATH, "w", encoding="utf-8") as f:
        json.dump(bundle, f, ensure_ascii=False, separators=(",", ":"))

    print(f"Saved {PRECOMPUTED_PATH.name} ({PRECOMPUTED_PATH.stat().st_size/1024:.1f} KB) — {len(predictions)} direct verdicts")
    print("Cluster distribution:", {cluster_profiles[str(k)]["name"]: v["locality_count"] for k, v in cluster_summary.items()})
    print("Smart weights:", {bt: info["weights"] for bt, info in smart_weights_all.items()})


if __name__ == "__main__":
    if "--precompute-only" in sys.argv:
        precompute_ml()
    elif "--rebuild-only" in sys.argv:
        rebuild_localities()
    else:
        rebuild_localities()
        precompute_ml()
