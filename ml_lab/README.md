# Machine Learning Lab: Spatial Hedonic Rent Valuation & Arbitrage Regressor

This directory is an **independent, isolated machine learning module** built to test, train, and evaluate a supervised commercial valuation model for Greater Chennai commercial localities before any production integration.

---

## 1. Objective
Predict the **Intrinsic Fair Market Rent (₹/sq.ft)** of any commercial location given its spatial micro-features, and calculate the **Commercial Arbitrage Index**:
$$\text{Arbitrage Index} = \left(\frac{\text{Predicted Fair Rent} - \text{Actual Rent}}{\text{Predicted Fair Rent}}\right) \times 100\%$$

- **Positive Arbitrage (+15% to +35%):** Commercial Bargain / Alpha Opportunity (rich infrastructure at lower rent).
- **Negative Arbitrage (-20% to -50%):** Overpriced / Rent Premium Bubble.

---

## 2. Experimental Setup & Cross-Validation Results

### 5-Fold Cross-Validation on High-Confidence Training Set (N = 916 localities):

| Algorithm | Mean $R^2$ Score | Mean Absolute Error (MAE) | Mean Abs % Error (MAPE) |
| :--- | :--- | :--- | :--- |
| **Baseline Ridge Regression** | 0.8193 | ₹7.65 / sq.ft | 13.0% |
| **Random Forest Regressor** | 0.9109 | ₹4.54 / sq.ft | 6.9% |
| **Extra Trees Regressor** | 0.9109 | ₹4.51 / sq.ft | 6.7% |
| **HistGradientBoosting Regressor** *(Selected Best)* | **0.9140 (91.4%)** | **₹4.16 / sq.ft** | **6.4%** |

### Final Holdout Test Set (20% Unseen Localities):
- **$R^2$ Score:** **0.8785 (87.8% variance explained)**
- **Mean Absolute Error (MAE):** **₹4.58 / sq.ft**
- **Root Mean Squared Error (RMSE):** **₹8.24 / sq.ft**
- **MAPE:** **6.99%**

---

## 3. Top Driving Features (Permutation Importance)
1. **Distance to T. Nagar (`dist_to_tnagar`):** 39.1%
2. **Distance to Guindy & OMR Tech Gateway (`dist_to_guindy_omr`):** 25.2%
3. **Longitude / East-Coast Proximity (`lon`):** 8.2%
4. **Distance to Airport (`dist_to_airport`):** 4.4%
5. **Transit Stops Frequency (`transit_stops`):** 3.0%

---

## 4. How to Test & Re-train

### To re-run the training benchmark:
```bash
python ml_lab/train_hedonic_rent_model.py
```

### To test predictions on any locality:
```bash
python ml_lab/predict_sample.py "Adyar"
python ml_lab/predict_sample.py "Velachery"
python ml_lab/predict_sample.py "Tambaram"
```

---

## 5. Artifacts
- **Model weights:** `ml_lab/models/hedonic_rent_regressor.joblib`
- **Evaluation report:** `ml_lab/evaluation_report.json`
