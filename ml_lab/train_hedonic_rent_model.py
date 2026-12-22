"""
Independent Machine Learning Lab: Spatial Hedonic Rent Valuation & Arbitrage Model.
Completely isolated from the main Locus application.
"""

import json
import sys
from pathlib import Path

# Ensure UTF-8 output on Windows terminal
if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
import numpy as np
import pandas as pd
import joblib

from sklearn.model_selection import GroupKFold, KFold, train_test_split, cross_validate
from sklearn.metrics import r2_score, mean_absolute_error, mean_squared_error, mean_absolute_percentage_error
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor, ExtraTreesRegressor
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.inspection import permutation_importance

# Paths
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
from api.hedonic_model import FEATURE_NAMES, build_feature_row

LOCALITIES_JSON = BASE_DIR / "api" / "localities.json"
OUTPUT_DIR = BASE_DIR / "api" / "models"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def load_and_engineer_features():
    """Loads raw localities data and constructs the shared 28-feature spatial vector."""
    print(f"Loading data from: {LOCALITIES_JSON}")
    with open(LOCALITIES_JSON, "r", encoding="utf-8") as f:
        data = json.load(f)

    localities = data.get("localities", {})
    records = []

    for loc_id, item in localities.items():
        rent = item.get("rent")
        if rent is None:
            continue
        row = build_feature_row(item)
        if row is None:
            continue

        row["id"] = loc_id
        row["name"] = item.get("locality_name") or item.get("name") or "Unknown"
        row["actual_rent"] = float(rent)
        row["rent_source"] = item.get("rent_source", "unknown")
        row["rent_confidence"] = float(item.get("rent_confidence", 0.0) or 0.0)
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

    print(f"\nTraining Dataset: {len(df_high_conf)} high-confidence estimated/interpolated localities")
    print(f"Rent range: ₹{df_high_conf['actual_rent'].min():.1f} - ₹{df_high_conf['actual_rent'].max():.1f}/sqft (Median: ₹{df_high_conf['actual_rent'].median():.1f})")

    feature_cols = list(FEATURE_NAMES)

    X = df_high_conf[feature_cols]
    y = df_high_conf["actual_rent"]
    groups_all = df_high_conf["name"].astype(str).str.strip().str.lower()

    # 80/20 Random Train-Test Split (kept for comparison with prior headline R²; leaks spatial interpolation)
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

    # Pick the best model based on highest 5-fold CV R2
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
    print(f"R² Score (Random Split, Estimated Data): {test_r2:.4f} ({test_r2*100:.1f}%)")
    print(f"Mean Absolute Error (MAE):     ₹{test_mae:.2f} / sq.ft")
    print(f"Root Mean Squared Error (RMSE): ₹{test_rmse:.2f} / sq.ft")
    print(f"Mean Abs Percentage Error (MAPE): {test_mape:.2f}%")
    print("="*50)

    # Honest Evaluation 1: GroupKFold holding out ENTIRE locality areas (n=916 estimated/interpolated)
    gkf = GroupKFold(n_splits=5)
    scoring_dict = {
        "r2": "r2",
        "mae": "neg_mean_absolute_error",
        "mape": "neg_mean_absolute_percentage_error",
        "rmse": "neg_root_mean_squared_error",
    }
    group_cv = cross_validate(models[best_name], X, y, cv=gkf, groups=groups_all, scoring=scoring_dict)
    group_area_cv_estimated = {
        "r2_score": float(round(group_cv["test_r2"].mean(), 4)),
        "mae_inr": float(round(-group_cv["test_mae"].mean(), 2)),
        "rmse_inr": float(round(-group_cv["test_rmse"].mean(), 2)),
        "mape_percent": float(round(-group_cv["test_mape"].mean() * 100, 2)),
        "n_groups": int(groups_all.nunique()),
        "n_rows": int(len(df_high_conf)),
    }

    # Honest Evaluation 2: Direct-only CSV benchmark rows (n=128 market estimates, no interpolated neighbors)
    df_direct = df[df["rent_source"] == "direct"].copy()
    X_direct = df_direct[feature_cols]
    y_direct = df_direct["actual_rent"]
    groups_direct = df_direct["name"].astype(str).str.strip().str.lower()

    direct_rand_cv_raw = cross_validate(models[best_name], X_direct, y_direct, cv=KFold(n_splits=5, shuffle=True, random_state=42), scoring=scoring_dict)
    direct_only_random_cv = {
        "r2_score": float(round(direct_rand_cv_raw["test_r2"].mean(), 4)),
        "mae_inr": float(round(-direct_rand_cv_raw["test_mae"].mean(), 2)),
        "rmse_inr": float(round(-direct_rand_cv_raw["test_rmse"].mean(), 2)),
        "mape_percent": float(round(-direct_rand_cv_raw["test_mape"].mean() * 100, 2)),
        "n_rows": int(len(df_direct)),
    }

    direct_group_cv_raw = cross_validate(models[best_name], X_direct, y_direct, cv=GroupKFold(n_splits=5), groups=groups_direct, scoring=scoring_dict)
    direct_only_group_area_cv = {
        "r2_score": float(round(direct_group_cv_raw["test_r2"].mean(), 4)),
        "mae_inr": float(round(-direct_group_cv_raw["test_mae"].mean(), 2)),
        "rmse_inr": float(round(-direct_group_cv_raw["test_rmse"].mean(), 2)),
        "mape_percent": float(round(-direct_group_cv_raw["test_mape"].mean() * 100, 2)),
        "n_groups": int(groups_direct.nunique()),
        "n_rows": int(len(df_direct)),
    }

    print("\n" + "="*68)
    print("HONEST AREA-HOLDOUT & DIRECT-ONLY RETEST (WHOLE-AREA GROUPKFOLD)")
    print("="*68)
    print(f"Estimated (n={len(df_high_conf)}, {groups_all.nunique()} areas) GroupKFold R²: {group_area_cv_estimated['r2_score']:.4f} | MAE: ₹{group_area_cv_estimated['mae_inr']:.2f} | MAPE: {group_area_cv_estimated['mape_percent']:.1f}%")
    print(f"Direct CSV (n={len(df_direct)}) Random 5-fold CV R²: {direct_only_random_cv['r2_score']:.4f} | MAE: ₹{direct_only_random_cv['mae_inr']:.2f} | MAPE: {direct_only_random_cv['mape_percent']:.1f}%")
    print(f"Direct CSV (n={len(df_direct)}, {groups_direct.nunique()} areas) GroupKFold R²: {direct_only_group_area_cv['r2_score']:.4f} | MAE: ₹{direct_only_group_area_cv['mae_inr']:.2f} | MAPE: {direct_only_group_area_cv['mape_percent']:.1f}%")
    print("="*68)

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
    safe_denom = test_records["predicted_fair_rent"].replace(0, np.nan)
    test_records["arbitrage_pct"] = np.round((test_records["rent_difference"] / safe_denom) * 100, 1).fillna(0.0)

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
            "test_rmse": float(round(test_rmse, 2)),
            "test_mape": float(round(test_mape, 2)),
            "group_area_r2_estimated": group_area_cv_estimated["r2_score"],
            "group_area_mae_estimated": group_area_cv_estimated["mae_inr"],
            "direct_only_group_r2": direct_only_group_area_cv["r2_score"],
            "direct_only_group_mae": direct_only_group_area_cv["mae_inr"],
            "label": "Rent model R² on estimated data",
        },
        "feature_importance": feature_importance
    }, model_save_path)
    print(f"\nTrained model artifact exported to: {model_save_path}")

    # Save comprehensive evaluation report JSON
    report_path = Path(__file__).resolve().parent / "evaluation_report.json"
    report_data = {
        "dataset_size": len(df_high_conf),
        "direct_dataset_size": len(df_direct),
        "data_disclosure": "Training targets come from data/rent_by_locality.csv (2025 market estimates, n=128 direct) and spatially interpolated rows (n=788). Not verified signed commercial leases.",
        "cross_validation_benchmark": results,
        "selected_best_model": best_name,
        "holdout_test_metrics": {
            "r2_score": float(round(test_r2, 4)),
            "mae_inr": float(round(test_mae, 2)),
            "rmse_inr": float(round(test_rmse, 2)),
            "mape_percent": float(round(test_mape, 2)),
        },
        "group_area_cv_estimated": group_area_cv_estimated,
        "direct_only_random_cv": direct_only_random_cv,
        "direct_only_group_area_cv": direct_only_group_area_cv,
        "top_features": feature_importance,
        "sample_undervalued": top_undervalued.to_dict(orient="records"),
        "sample_overvalued": top_overvalued.to_dict(orient="records")
    }

    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report_data, f, indent=2)
    print(f"Evaluation report JSON saved to: {report_path}")

if __name__ == "__main__":
    run_ml_benchmark()
