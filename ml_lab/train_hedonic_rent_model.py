"""
Independent Machine Learning Lab: Spatial Hedonic Rent Valuation & Arbitrage Model.
Completely isolated from the main Locus application.
"""

import json
import math
import os
import sys
from pathlib import Path

# Ensure UTF-8 output on Windows terminal
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
import pandas as pd
import joblib

from sklearn.model_selection import KFold, train_test_split, cross_validate
from sklearn.metrics import r2_score, mean_absolute_error, mean_squared_error, mean_absolute_percentage_error
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor, ExtraTreesRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.inspection import permutation_importance

# Paths
BASE_DIR = Path(__file__).resolve().parent.parent
LOCALITIES_JSON = BASE_DIR / "api" / "localities.json"
OUTPUT_DIR = Path(__file__).resolve().parent / "models"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Known Chennai Commercial Epicenters for spatial distance features
EPICENTERS = {
    "dist_to_tnagar": (13.0418, 80.2341),       # Core retail high street
    "dist_to_nungambakkam": (13.0600, 80.2450), # Central corporate district
    "dist_to_guindy_omr": (13.0067, 80.2206),   # Tech corridor gateway
    "dist_to_parrys_cbd": (13.0930, 80.2830),   # Old financial district
    "dist_to_airport": (12.9830, 80.1690),      # Connectivity hub
}

def haversine_km(lat1, lon1, lat2, lon2):
    """Computes great-circle distance between two points in km."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def load_and_engineer_features():
    """Loads raw localities data and constructs rich spatial and commercial features."""
    print(f"Loading data from: {LOCALITIES_JSON}")
    with open(LOCALITIES_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    localities = data.get("localities", {})
    records = []

    for loc_id, item in localities.items():
        rent = item.get("rent")
        lat = item.get("actual_lat") or item.get("lat")
        lon = item.get("actual_lon") or item.get("lon")
        rent_source = item.get("rent_source", "unknown")
        rent_conf = item.get("rent_confidence", 0.0)

        # Must have valid rent and coordinates
        if rent is None or lat is None or lon is None:
            continue

        poi_count = item.get("poi_count", 0)
        shops = item.get("shops", 0)
        transit_stops = item.get("transit_stops", 0)
        bus_stops = item.get("bus_stops", 0)
        metro_stops = item.get("metro_stops", 0)
        amenities = item.get("amenities", 0)

        bts = item.get("business_types", {})
        restaurants = bts.get("restaurant", 0)
        medical = bts.get("medical", 0)
        laptop_elec = bts.get("laptop", 0)
        mobile = bts.get("mobile", 0)
        auto = bts.get("automobile", 0)
        stationery = bts.get("stationery", 0)

        row = {
            "id": loc_id,
            "name": item.get("locality_name") or item.get("name") or "Unknown",
            "lat": lat,
            "lon": lon,
            "actual_rent": float(rent),
            "rent_source": rent_source,
            "rent_confidence": float(rent_conf),
            
            # Raw features
            "poi_count": poi_count,
            "shops": shops,
            "transit_stops": transit_stops,
            "bus_stops": bus_stops,
            "metro_stops": metro_stops,
            "amenities": amenities,
            "restaurants": restaurants,
            "medical": medical,
            "mobile": mobile,
            "laptop_elec": laptop_elec,
            "automobile": auto,
            "stationery": stationery,

            # Engineered Ratios & Log-transforms
            "log_poi": np.log1p(poi_count),
            "log_shops": np.log1p(shops),
            "retail_intensity": shops / (poi_count + 1),
            "transit_per_shop": transit_stops / (shops + 1),
            "metro_flag": 1 if metro_stops > 0 else 0,
            "restaurant_density": restaurants / (poi_count + 1),
            "medical_density": medical / (poi_count + 1),
            "commercial_specialization": (restaurants + mobile + laptop_elec) / (poi_count + 1),
        }

        # Spatial Distance Features to Key Epicenters
        for epic_name, (elat, elon) in EPICENTERS.items():
            row[epic_name] = haversine_km(lat, lon, elat, elon)

        # Distance to minimum epicenter (closest commercial magnet)
        row["min_dist_to_any_cbd"] = min(row[epic_name] for epic_name in EPICENTERS)

        records.append(row)

    df = pd.DataFrame(records)
    print(f"Total processed localities: {len(df)}")
    return df

def run_ml_benchmark():
    """Trains and compares 4 regression algorithms using 5-Fold Cross Validation."""
    df = load_and_engineer_features()

    # Filter to High-Confidence Ground Truth Data
    # direct (128) + nearby_interpolated (788) with confidence >= 0.35
    df_high_conf = df[
        (df["rent_source"].isin(["direct", "nearby_interpolated"])) &
        (df["rent_confidence"] >= 0.35)
    ].copy()

    print(f"\nTraining Dataset: {len(df_high_conf)} high-confidence commercial localities")
    print(f"Rent range: ₹{df_high_conf['actual_rent'].min():.1f} - ₹{df_high_conf['actual_rent'].max():.1f}/sqft (Median: ₹{df_high_conf['actual_rent'].median():.1f})")

    feature_cols = [
        "lat", "lon",
        "poi_count", "shops", "transit_stops", "bus_stops", "metro_stops", "amenities",
        "restaurants", "medical", "mobile", "laptop_elec", "automobile", "stationery",
        "log_poi", "log_shops", "retail_intensity", "transit_per_shop", "metro_flag",
        "restaurant_density", "medical_density", "commercial_specialization",
        "dist_to_tnagar", "dist_to_nungambakkam", "dist_to_guindy_omr",
        "dist_to_parrys_cbd", "dist_to_airport", "min_dist_to_any_cbd"
    ]

    X = df_high_conf[feature_cols]
    y = df_high_conf["actual_rent"]

    # 80/20 Train-Test Split for final unbiased hold-out test
    X_train, X_test, y_train, y_test, train_idx, test_idx = train_test_split(
        X, y, df_high_conf.index, test_size=0.20, random_state=42
    )

    models = {
        "Baseline Ridge Regression": Pipeline([
            ("scaler", StandardScaler()),
            ("reg", Ridge(alpha=10.0))
        ]),
        "Random Forest Regressor": RandomForestRegressor(
            n_estimators=150, max_depth=10, min_samples_leaf=3, random_state=42
        ),
        "Extra Trees Regressor": ExtraTreesRegressor(
            n_estimators=150, max_depth=10, min_samples_leaf=2, random_state=42
        ),
        "HistGradientBoosting Regressor": HistGradientBoostingRegressor(
            max_iter=150, max_depth=6, learning_rate=0.06, min_samples_leaf=5, random_state=42
        ),
    }

    results = {}
    print("\n" + "="*75)
    print("5-FOLD CROSS VALIDATION BENCHMARK (On Training Set)")
    print("="*75)
    print(f"{'Algorithm':<32} | {'R2 Score':<10} | {'MAE (₹/sqft)':<14} | {'MAPE (%)':<10}")
    print("-" * 75)

    kf = KFold(n_splits=5, shuffle=True, random_state=42)

    for name, model in models.items():
        scoring = {
            "r2": "r2",
            "mae": "neg_mean_absolute_error",
            "mape": "neg_mean_absolute_percentage_error",
            "rmse": "neg_root_mean_squared_error"
        }
        cv_scores = cross_validate(model, X_train, y_train, cv=kf, scoring=scoring)
        
        mean_r2 = cv_scores["test_r2"].mean()
        mean_mae = -cv_scores["test_mae"].mean()
        mean_mape = -cv_scores["test_mape"].mean() * 100
        mean_rmse = -cv_scores["test_rmse"].mean()

        results[name] = {
            "cv_r2": float(round(mean_r2, 4)),
            "cv_mae": float(round(mean_mae, 2)),
            "cv_mape": float(round(mean_mape, 2)),
            "cv_rmse": float(round(mean_rmse, 2)),
        }

        print(f"{name:<32} | {mean_r2:.4f}     | ₹{mean_mae:.2f}         | {mean_mape:.1f}%")

    print("="*75)

    # Pick the best model based on R2 / MAE
    best_name = max(results, key=lambda k: results[k]["cv_r2"])
    best_model = models[best_name]

    print(f"\nBest Performing Model: {best_name}")
    print("Fitting best model on full training set and testing on 20% Unseen Holdout Set...")

    best_model.fit(X_train, y_train)
    y_pred = best_model.predict(X_test)

    test_r2 = r2_score(y_test, y_pred)
    test_mae = mean_absolute_error(y_test, y_pred)
    test_rmse = mean_squared_error(y_test, y_pred) ** 0.5
    test_mape = mean_absolute_percentage_error(y_test, y_pred) * 100

    print("\n" + "="*50)
    print("FINAL UNSEEN TEST EVALUATION METRICS")
    print("="*50)
    print(f"R² Score (Variance Explained): {test_r2:.4f} ({test_r2*100:.1f}%)")
    print(f"Mean Absolute Error (MAE):     ₹{test_mae:.2f} / sq.ft")
    print(f"Root Mean Squared Error (RMSE): ₹{test_rmse:.2f} / sq.ft")
    print(f"Mean Abs Percentage Error (MAPE): {test_mape:.2f}%")
    print("="*50)

    # Feature Importance Evaluation
    feature_importance = {}
    if hasattr(best_model, "feature_importances_"):
        importances = best_model.feature_importances_
        sorted_idx = np.argsort(importances)[::-1]
        print("\nTOP 10 MOST INFLUENTIAL SPATIAL FEATURES:")
        for idx in sorted_idx[:10]:
            feat_name = feature_cols[idx]
            feat_weight = importances[idx]
            feature_importance[feat_name] = float(round(feat_weight * 100, 2))
            print(f"  • {feat_name:<28} : {feat_weight*100:.2f}%")
    else:
        # Use Permutation Importance for pipelines / HistGradientBoosting
        perm = permutation_importance(best_model, X_test, y_test, n_repeats=5, random_state=42)
        sorted_idx = np.argsort(perm.importances_mean)[::-1]
        print("\nTOP 10 PERMUTATION FEATURE IMPORTANCE:")
        for idx in sorted_idx[:10]:
            feat_name = feature_cols[idx]
            feat_score = perm.importances_mean[idx]
            feature_importance[feat_name] = float(round(feat_score, 4))
            print(f"  • {feat_name:<28} : {feat_score:.4f}")

    # Arbitrage Index Demonstration on Test Set
    test_records = df_high_conf.loc[test_idx].copy()
    test_records["predicted_fair_rent"] = np.round(y_pred, 1)
    test_records["rent_difference"] = test_records["predicted_fair_rent"] - test_records["actual_rent"]
    test_records["arbitrage_pct"] = np.round((test_records["rent_difference"] / test_records["predicted_fair_rent"]) * 100, 1)

    # Top Undervalued Opportunities (Predicted > Actual: Bargain commercial nodes)
    top_undervalued = test_records.sort_values(by="arbitrage_pct", ascending=False).head(5)[
        ["name", "actual_rent", "predicted_fair_rent", "arbitrage_pct", "poi_count", "transit_stops"]
    ]

    # Top Overvalued Localities (Actual > Predicted: Bubble / Overpriced nodes)
    top_overvalued = test_records.sort_values(by="arbitrage_pct", ascending=True).head(5)[
        ["name", "actual_rent", "predicted_fair_rent", "arbitrage_pct", "poi_count", "transit_stops"]
    ]

    print("\n" + "="*80)
    print("TOP 5 COMMERCIALLY UNDERVALUED LOCALITIES (ARBITRAGE OPPORTUNITIES)")
    print("(High footfall/transit relative to lower rent)")
    print("="*80)
    print(top_undervalued.to_string(index=False))

    print("\n" + "="*80)
    print("TOP 5 OVERPRICED LOCALITIES (RENT PREMIUM BUBBLE)")
    print("(Asking rent exceeds what spatial infrastructure justifies)")
    print("="*80)
    print(top_overvalued.to_string(index=False))

    # Save Best Model Artifact
    model_save_path = OUTPUT_DIR / "hedonic_rent_regressor.joblib"
    joblib.dump({
        "model": best_model,
        "feature_names": feature_cols,
        "algorithm": best_name,
        "metrics": {
            "test_r2": float(round(test_r2, 4)),
            "test_mae": float(round(test_mae, 2)),
            "test_mape": float(round(test_mape, 2)),
        },
        "feature_importance": feature_importance
    }, model_save_path)
    print(f"\nTrained model artifact exported to: {model_save_path}")

    # Save comprehensive evaluation report JSON
    report_path = OUTPUT_DIR.parent / "evaluation_report.json"
    report_data = {
        "dataset_size": len(df_high_conf),
        "cross_validation_benchmark": results,
        "selected_best_model": best_name,
        "holdout_test_metrics": {
            "r2_score": float(round(test_r2, 4)),
            "mae_inr": float(round(test_mae, 2)),
            "rmse_inr": float(round(test_rmse, 2)),
            "mape_percent": float(round(test_mape, 2)),
        },
        "top_features": feature_importance,
        "sample_undervalued": top_undervalued.to_dict(orient="records"),
        "sample_overvalued": top_overvalued.to_dict(orient="records")
    }

    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report_data, f, indent=2)
    print(f"Evaluation report JSON saved to: {report_path}")

if __name__ == "__main__":
    run_ml_benchmark()
