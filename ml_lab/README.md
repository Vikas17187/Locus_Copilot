# ML Lab — Spatial Hedonic Rent Valuation

Training, benchmarking, and standalone inference utilities for the hedonic commercial rent regressor (`api/models/hedonic_rent_regressor.joblib`, trained with `scikit-learn==1.8.0`). Runtime API predictions are served from the precomputed bundle `api/ml_precomputed.json` (`434.5 KB`) so serverless cold starts never import `pandas`, `scikit-learn`, or `joblib`.

## Honest Evaluation Benchmark (`evaluation_report.json`)

Training targets come from `data/rent_by_locality.csv` (**128** direct locality market estimates from 2025, not signed lease contracts) and **788** spatially interpolated rows (`confidence >= 0.35`, total `n=916`).

### Random Split vs Whole-Area Holdout (`GroupKFold` by locality)

| Evaluation setup | Rows | Areas | R² | MAE (₹/sqft) | RMSE (₹/sqft) | MAPE |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Random 80/20 split (estimated + interpolated) | 916 | 254 | `0.9007` (`90.1%`) | `₹4.63` | `₹7.35` | `7.6%` |
| **Whole-area GroupKFold (estimated + interpolated)** | 916 | 254 | **`0.8850` (`88.5%`)** | **`₹5.58`** | — | **`9.0%`** |
| Direct CSV only — random 5-fold CV | 128 | 128 | `0.7667` (`76.7%`) | `₹8.52` | — | `11.5%` |
| **Direct CSV only — whole-area GroupKFold** | 128 | 128 | **`0.7850` (`78.5%`)** | **`₹8.87`** | — | **`12.0%`** |

### 5-Fold Random CV Algorithm Comparison (`n=916` estimated data)

| Algorithm | 5-Fold CV R² | CV MAE (₹/sqft) | CV MAPE |
| :--- | :---: | :---: | :---: |
| Baseline Ridge Regression | `0.8235` | `₹7.48` | `12.7%` |
| Random Forest Regressor | `0.9036` | `₹4.86` | `7.2%` |
| **Extra Trees Regressor** *(Selected)* | **`0.9091`** | **`₹4.72`** | **`7.0%`** |
| HistGradientBoosting Regressor | `0.9013` | `₹4.72` | `7.0%` |

> **Disclosure:** Always label the `90.1%` / `88.5%` figures as **"Rent model R² on estimated data"**, never as `"accuracy"`. Holding out whole areas on the 128 direct market-estimate rows gives R² = `0.785` (`MAE ₹8.87/sqft`). Verified signed commercial lease data is required before treating outputs as appraisal-grade valuations.

## Usage

```powershell
# 1. Enrich api/localities.json with transit distances, landmarks, streets, and rent_quality
.venv\Scripts\python scripts\enrich_and_precompute.py --enrich-only

# 2. Retrain hedonic rent model & run honest GroupKFold + direct-only retest
.venv\Scripts\python ml_lab\train_hedonic_rent_model.py

# 3. Rebuild api/ml_precomputed.json (clusters, smart weights, all 4,345 fair-rent predictions)
.venv\Scripts\python scripts\enrich_and_precompute.py --precompute-only
```
