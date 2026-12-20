# ML Lab — Spatial Hedonic Rent Valuation

Training, benchmarking, and standalone inference utilities for the hedonic commercial rent regressor deployed inside LOCUS (`api/models/hedonic_rent_regressor.joblib`, loaded by `api/hedonic_model.py`).

## Current Benchmark (`evaluation_report.json`)

Trained on **916** high-confidence locality rows (`direct` + `nearby_interpolated`, confidence >= `0.35`) with 28 shared spatial, POI, retail, transit, and CBD-distance features (`api.hedonic_model.FEATURE_NAMES`):

| Algorithm | 5-Fold CV R² | CV MAE (₹/sqft) | CV MAPE |
| :--- | :---: | :---: | :---: |
| Baseline Ridge Regression | `0.8235` | `₹7.48` | `12.67%` |
| Random Forest Regressor | `0.9036` | `₹4.86` | `7.23%` |
| **Extra Trees Regressor** *(Selected Best)* | **`0.9091`** | **`₹4.72`** | **`7.01%`** |
| HistGradientBoosting Regressor | `0.9013` | `₹4.72` | `7.02%` |

### Holdout Test Metrics (20% split)

- **R² Score:** `0.9007` (`90.1%`)
- **MAE:** `₹4.63 / sq.ft`
- **RMSE:** `₹7.35 / sq.ft`
- **MAPE:** `7.55%`

### Top Feature Importances (Impurity)

1. `dist_to_tnagar` — `22.72%`
2. `dist_to_nungambakkam` — `11.11%`
3. `transit_stops` — `9.77%`
4. `dist_to_guindy_omr` — `9.64%`
5. `bus_stops` — `9.17%`

> **Methodological note:** `86%` of the 916 training rows are `nearby_interpolated` around 128 direct rent anchors, and random `KFold` splits neighboring cells across train/test. Treat the `90.1%` R² score as an in-sample spatial interpolation benchmark rather than an out-of-region generalization guarantee.

## Usage

```powershell
# Retrain model directly to api/models/hedonic_rent_regressor.joblib and refresh evaluation_report.json
.venv\Scripts\python ml_lab\train_hedonic_rent_model.py

# Run sample inference demo
.venv\Scripts\python ml_lab\predict_sample.py "T Nagar"
```
