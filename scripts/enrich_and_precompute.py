"""
Enrich api/localities.json with:
- Distance to nearest transit stop (from data/transit_stops.geojson, 1,234 stops)
- Distance to nearest metro/rail stop
- Continuous distance-based accessibility_normalized across all 4,345 H3 zones
- Notable landmark & clean street per H3 cell (streaming data/overture_chennai_pois.geojson)
- Disambiguated display_label so repeated locality names are easy to tell apart
- rent_quality: "direct_benchmark" (for CSV direct matches, market estimates) vs "estimated"

Preserves existing rent, rent_source, rent_confidence, business_types, coordinates, and H3 IDs.
Also builds api/ml_precomputed.json AFTER ml_lab/train_hedonic_rent_model.py runs (or invoke with --precompute).
"""

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

import h3
import numpy as np

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent.parent
LOCALITIES_PATH = BASE_DIR / "api" / "localities.json"
TRANSIT_PATH = BASE_DIR / "data" / "transit_stops.geojson"
POIS_PATH = BASE_DIR / "data" / "overture_chennai_pois.geojson"
PRECOMPUTED_PATH = BASE_DIR / "api" / "ml_precomputed.json"
REPORT_PATH = BASE_DIR / "ml_lab" / "evaluation_report.json"

GENERIC_STREETS = {
    "road", "rd", "street", "st", "main road", "high road", "main rd", "high rd",
    "salai", "avenue", "ave", "lane", "ln", "cross street", "cross road", "cross rd",
    "bypass road", "bypass", "service road", "link road", "1st street", "2nd street",
    "3rd street", "first street", "second street", "north", "south", "east", "west",
    "main", "street road",
}

ROAD_RE = re.compile(
    r"\b(road|rd|street|st|salai|avenue|ave|lane|ln|highway|high rd|high road|main rd|main road|marg|bypass|expressway)\b",
    re.I,
)

PREFERRED_CATS = {
    "shopping_mall", "department_store", "supermarket", "cinema", "hospital", "university",
    "college", "school", "bank", "hotel", "temple", "hindu_temple", "church", "mosque",
    "park", "plaza", "landmark_and_historical_building", "monument", "library", "museum",
    "train_station", "subway_station", "bus_station", "metro_station", "post_office",
    "restaurant", "cafe", "bakery", "pharmacy", "gym", "stadium", "market", "public_market",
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


def clean_street(freeform: str) -> str:
    if not freeform or not isinstance(freeform, str):
        return ""
    s = re.sub(r"\s+", " ", freeform).strip()
    for part in (p.strip() for p in s.split(",") if p.strip()):
        # Strip leading door/plot numbers
        p_clean = re.sub(
            r"^(?:no\.?|old\s*no\.?|new\s*no\.?|plot|door|shop|flat|block)?\s*[\d]+[\dA-Za-z/-]*\s*,?\s+",
            "",
            part,
            flags=re.I,
        ).strip(" -.,#")
        # Ignore vague/numbered-only labels
        if not p_clean or not ROAD_RE.search(p_clean):
            continue
        if p_clean.lower().strip(" .") in GENERIC_STREETS:
            continue
        if len(p_clean) < 7 or len(p_clean) > 40:
            continue
        if re.match(r"^(?:\d+(?:st|nd|rd|th)?\s+)?(?:cross|main|street|road|lane|avenue)\b$", p_clean, re.I):
            continue
        if any(tok in p_clean.lower() for tok in ("http", "@", "chennai", "tamil nadu", "pin", "india")):
            continue
        if not p_clean.isascii():
            continue
        return p_clean
    return ""


def clean_landmark(name: str) -> str:
    if not name or not isinstance(name, str):
        return ""
    s = re.sub(r"\s+", " ", name).strip(" -.,|/")
    if len(s) < 4 or len(s) > 40:
        return ""
    if re.match(r"^[\d\W_]+$", s):
        return ""
    low = s.lower()
    if any(tok in low for tok in ("http", "www.", "@", ".com", ".in", "apartment rentals")):
        return ""
    if low in ("chennai", "tamil nadu", "india"):
        return ""
    return s


def load_transit_stops():
    with open(TRANSIT_PATH, "r", encoding="utf-8") as f:
        geo = json.load(f)
    stops = []
    rapid_stops = []  # metro + rail
    for feat in geo.get("features", []):
        coords = (feat.get("geometry") or {}).get("coordinates")
        if not coords or len(coords) < 2:
            continue
        lon, lat = float(coords[0]), float(coords[1])
        props = feat.get("properties") or {}
        name = (props.get("name") or "").strip()
        if props.get("station") == "subway" or props.get("subway") == "yes" or "metro" in name.lower():
            stype = "metro"
        elif props.get("railway") in ("stop", "station", "halt") or props.get("train") == "yes":
            stype = "rail"
        else:
            stype = "bus"
        if not name:
            name = f"{stype.title()} stop"
        stops.append((lat, lon, name, stype))
        if stype in ("metro", "rail"):
            rapid_stops.append((lat, lon, name, stype))
    return stops, rapid_stops


def extract_landmarks_and_streets(locs: dict, target_res: int):
    best_landmark = {}
    street_votes = {}

    if not POIS_PATH.exists():
        print(f"[Warn] {POIS_PATH} not found; skipping POI landmark extraction.")
        return best_landmark, {}

    count = 0
    with open(POIS_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("{") or '"Feature"' not in line:
                continue
            if line.endswith(","):
                line = line[:-1]
            try:
                feat = json.loads(line)
            except Exception:
                continue
            count += 1
            coords = (feat.get("geometry") or {}).get("coordinates")
            if not coords or len(coords) < 2:
                continue
            lon, lat = float(coords[0]), float(coords[1])
            cell = h3.latlng_to_cell(lat, lon, target_res)
            if cell not in locs:
                continue
            props = feat.get("properties") or {}
            conf = float(props.get("confidence") or 0.0)
            cat = str((props.get("categories") or {}).get("primary") or props.get("basic_category") or "").lower()
            raw_name = (props.get("names") or {}).get("primary") or ""
            lm = clean_landmark(raw_name)
            if lm:
                bonus = 0.35 if cat in PREFERRED_CATS else 0.0
                ascii_bonus = 0.15 if lm.isascii() else -0.35
                len_bonus = 0.10 if 5 <= len(lm) <= 28 else 0.0
                score = conf + bonus + ascii_bonus + len_bonus
                prev = best_landmark.get(cell)
                if prev is None or score > prev[0]:
                    best_landmark[cell] = (score, lm)

            addrs = props.get("addresses") or []
            if addrs and isinstance(addrs[0], dict):
                st = clean_street(addrs[0].get("freeform", ""))
                if st:
                    street_votes.setdefault(cell, Counter())[st] += 1

    best_street = {cell: cnt.most_common(1)[0][0] for cell, cnt in street_votes.items() if cnt}
    best_lm_str = {cell: val[1] for cell, val in best_landmark.items()}
    print(f"Streamed {count:,} POIs -> {len(best_lm_str):,} landmarks, {len(best_street):,} clean streets")
    return best_lm_str, best_street


def compass_dir(dlat: float, dlon: float) -> str:
    angle = math.degrees(math.atan2(dlon, dlat))  # 0=N, 90=E, -90=W
    dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    idx = int(((angle + 22.5) % 360) // 45)
    return dirs[idx]


def enrich_localities():
    with open(LOCALITIES_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    locs = data["localities"]
    target_res = h3.get_resolution(next(iter(locs.keys())))
    stops, rapid_stops = load_transit_stops()
    print(f"Loaded {len(locs):,} H3 res-{target_res} zones and {len(stops):,} transit stops ({len(rapid_stops):,} metro/rail)")

    landmarks, streets = extract_landmarks_and_streets(locs, target_res)

    # Compute local centroid per base name for compass disambiguation fallback
    name_coords = {}
    for loc in locs.values():
        nm = (loc.get("locality_name") or loc.get("name") or "").strip()
        name_coords.setdefault(nm, []).append((float(loc["lat"]), float(loc["lon"])))
    name_centroids = {
        nm: (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        for nm, pts in name_coords.items()
    }

    max_local_stops = max((int(l.get("transit_stops", 0) or 0) for l in locs.values()), default=1) or 1

    # Enrich each zone
    within_1km = 0
    within_2km = 0
    direct_count = 0
    estimated_count = 0
    for loc_id, loc in locs.items():
        lat, lon = float(loc["lat"]), float(loc["lon"])

        # Nearest transit stop (any)
        best_d, best_name, best_type = 999.0, "", "bus"
        for slat, slon, sname, stype in stops:
            if abs(slat - lat) > 0.20 or abs(slon - lon) > 0.20:
                continue
            d = haversine_km(lat, lon, slat, slon)
            if d < best_d:
                best_d, best_name, best_type = d, sname, stype
        if best_d == 999.0:
            for slat, slon, sname, stype in stops:
                d = haversine_km(lat, lon, slat, slon)
                if d < best_d:
                    best_d, best_name, best_type = d, sname, stype

        # Nearest metro/rail stop
        best_rd, best_rname = 999.0, ""
        for slat, slon, sname, stype in rapid_stops:
            if abs(slat - lat) > 0.35 or abs(slon - lon) > 0.35:
                continue
            d = haversine_km(lat, lon, slat, slon)
            if d < best_rd:
                best_rd, best_rname = d, sname
        if best_rd == 999.0:
            for slat, slon, sname, stype in rapid_stops:
                d = haversine_km(lat, lon, slat, slon)
                if d < best_rd:
                    best_rd, best_rname = d, sname

        if best_d <= 1.0:
            within_1km += 1
        if best_d <= 2.0:
            within_2km += 1

        # Smooth distance-based transit score (eliminates 94% hard zeros while rewarding in-zone stops & rail)
        local_stops = int(loc.get("transit_stops", 0) or 0)
        local_norm = math.log1p(local_stops) / math.log1p(max_local_stops)
        prox_score = math.exp(-best_d / 2.2)
        rapid_prox = math.exp(-best_rd / 3.0)
        acc_norm = min(1.0, max(0.0, 0.72 * prox_score + 0.16 * local_norm + 0.12 * rapid_prox))

        # Keep existing rent values intact; add honest rent_quality flag
        r_src = loc.get("rent_source", "unknown")
        if r_src == "direct":
            rent_quality = "direct_benchmark"
            direct_count += 1
        else:
            rent_quality = "estimated"
            estimated_count += 1

        lm = landmarks.get(loc_id, "")
        st = streets.get(loc_id, "")

        # Compact disambiguation hint
        short_id = loc_id[6:10].upper() if len(loc_id) >= 10 else loc_id[-4:].upper()
        base_nm = (loc.get("locality_name") or loc.get("name") or "Chennai").strip()
        if st:
            sublabel = st
        elif lm:
            sublabel = f"Near {lm}"
        elif best_d <= 2.5 and best_name and best_name.lower() not in ("bus stop", "metro stop", "rail stop"):
            sublabel = f"{best_d:.1f} km to {best_name}"
        else:
            clat, clon = name_centroids.get(base_nm, (lat, lon))
            cdir = compass_dir(lat - clat, lon - clon)
            sublabel = f"{cdir} sector · {short_id}"

        loc["nearest_transit_km"] = round(best_d, 2)
        loc["nearest_transit_name"] = best_name
        loc["nearest_transit_type"] = best_type
        loc["nearest_metro_km"] = round(best_rd, 2)
        loc["nearest_metro_name"] = best_rname
        loc["accessibility_normalized"] = round(acc_norm, 6)
        loc["rent_quality"] = rent_quality
        loc["landmark"] = lm
        loc["street"] = st
        loc["sublabel"] = sublabel
        loc["display_label"] = f"{base_nm} · {sublabel}"

    # Ensure uniqueness on display_label if two cells share identical street/landmark
    seen = Counter()
    for loc_id, loc in locs.items():
        seen[loc["display_label"]] += 1
    dups = {k for k, v in seen.items() if v > 1}
    if dups:
        for loc_id, loc in locs.items():
            if loc["display_label"] in dups:
                short_id = loc_id[6:10].upper() if len(loc_id) >= 10 else loc_id[-4:].upper()
                loc["sublabel"] = f"{loc['sublabel']} ({short_id})"
                base_nm = (loc.get("locality_name") or loc.get("name") or "Chennai").strip()
                loc["display_label"] = f"{base_nm} · {loc['sublabel']}"

    unique_labels = len({l["display_label"] for l in locs.values()})
    acc_vals = sorted(l["accessibility_normalized"] for l in locs.values())
    with open(LOCALITIES_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))

    size_mb = LOCALITIES_PATH.stat().st_size / (1024 * 1024)
    print(f"Saved enriched {LOCALITIES_PATH.name} ({size_mb:.2f} MB)")
    print(f"  direct_benchmark: {direct_count:,} | estimated: {estimated_count:,}")
    print(f"  transit <= 1km: {within_1km:,} ({within_1km/len(locs)*100:.1f}%) | <= 2km: {within_2km:,} ({within_2km/len(locs)*100:.1f}%)")
    print(f"  accessibility_normalized: min={acc_vals[0]:.3f}, p25={acc_vals[len(acc_vals)//4]:.3f}, p50={acc_vals[len(acc_vals)//2]:.3f}, p75={acc_vals[3*len(acc_vals)//4]:.3f}, max={acc_vals[-1]:.3f}")
    print(f"  unique display_labels: {unique_labels:,}/{len(locs):,}")


def precompute_ml():
    """Precompute clusters, smart weights, and hedonic fair-rent predictions into api/ml_precomputed.json."""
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

    # Load model directly from joblib artifact to precompute all 4,345 predictions
    hedonic_predictor._load_model()
    if not hedonic_predictor.is_available:
        raise RuntimeError(f"Hedonic model unavailable: {hedonic_predictor.load_error}")

    predictions = {}
    for loc_id, loc in locs.items():
        pred_rent, arb_pct, verdict = hedonic_predictor.predict_fair_rent(loc)
        predictions[loc_id] = {
            "fair_rent": pred_rent,
            "arbitrage_pct": arb_pct,
            "verdict": verdict,
        }

    eval_report = {}
    if REPORT_PATH.exists():
        with open(REPORT_PATH, "r", encoding="utf-8") as f:
            eval_report = json.load(f)

    direct_count = sum(1 for l in locs.values() if l.get("rent_source") == "direct")
    estimated_count = len(locs) - direct_count
    transit_1km = sum(1 for l in locs.values() if (l.get("nearest_transit_km") or 999) <= 1.0)
    transit_2km = sum(1 for l in locs.values() if (l.get("nearest_transit_km") or 999) <= 2.0)

    bundle = {
        "meta": {
            "algorithm": hedonic_predictor.algorithm,
            "sklearn_version": sklearn.__version__,
            "total_zones": len(locs),
            "direct_benchmark_zones": direct_count,
            "estimated_zones": estimated_count,
            "transit_within_1km_zones": transit_1km,
            "transit_within_2km_zones": transit_2km,
            "unique_base_names": len({l.get("locality_name") or l.get("name") for l in locs.values()}),
            "unique_display_labels": len({l.get("display_label") for l in locs.values()}),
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

    size_kb = PRECOMPUTED_PATH.stat().st_size / 1024
    print(f"Saved {PRECOMPUTED_PATH.name} ({size_kb:.1f} KB) with {len(predictions):,} predictions, "
          f"{len(cluster_profiles)} cluster profiles, {len(smart_weights_all)} smart-weight profiles.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--enrich-only", action="store_true")
    parser.add_argument("--precompute-only", action="store_true")
    args = parser.parse_args()

    if not args.precompute_only:
        enrich_localities()
    if not args.enrich_only:
        precompute_ml()
