# ML Lab — Spatial Hedonic Rent Valuation

Training, benchmarking, and standalone inference utilities for the hedonic commercial rent regressor (`api/models/hedonic_rent_regressor.joblib`, trained with `scikit-learn==1.8.0`). Runtime API predictions are served from `api/ml_precomputed.json` (`99.1 KB`, **128 direct CSV source zones only** — estimated zones are never compared against another estimate).

## Honest Evaluation Benchmark (`evaluation_report.json`)

Training rents were rebuilt cleanly from `data/rent_by_locality.csv` (**128** direct matches at `1.00×` exact source value, zero multipliers).

| Evaluation setup | Rows | Areas | R² | MAE (₹/sqft) | MAPE |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Direct CSV only — whole-area GroupKFold (Headline)** | 128 | 128 | **`0.7405` (`74.1%`)** | **`₹7.39`** | **`11.1%`** |
| Direct CSV only — random 5-fold CV | 128 | 128 | `0.7371` (`73.7%`) | `₹6.91` | `10.5%` |
| Interpolated + direct — whole-area GroupKFold | 916 | 254 | `0.9562` (`95.6%`) | `₹2.64` | `4.9%` |
| Interpolated + direct — random 80/20 split | 916 | 254 | `0.9844` (`98.4%`) | `₹1.58` | `2.9%` |

> **Why headline `74.1%` instead of `95.6%`?** Because `86%` of the `916`-row dataset is IDW-interpolated from the `128` CSV anchors, any model evaluated on those interpolated rows is largely relearning the interpolation formula. Always treat **`74.1%` R² (`MAE ₹7.39/sqft`)** on the 128 direct market-estimate rows as the honest benchmark. Signed lease contracts are still needed before treating values as appraisals.

## Rebuild Pipeline

```powershell
.venv\Scripts\python scripts\fix_data_trust.py --rebuild-only
.venv\Scripts\python ml_lab\train_hedonic_rent_model.py
.venv\Scripts\python scripts\fix_data_trust.py --precompute-only
```
