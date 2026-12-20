# LOCUS

Spatial commercial intelligence and retail site selection platform for Chennai.

## Architecture

- **Backend (`api/`):** Python FastAPI (`api/index.py`) deployed via `@vercel/python`.
  - Multi-criteria H3 scoring engine (`api/scoring_engine.py`)
  - K-Means economic zone clustering & smart weights (`api/ml_engine.py`)
  - Hedonic Extra Trees rent valuation model (`api/hedonic_model.py`, artifact `api/models/hedonic_rent_regressor.joblib`)
  - Live Google Places API (New) telemetry with daily circuit breaker & cache (`api/google_maps.py`)
  - Commercial due-diligence memo generator (`api/ai_memo.py`, Gemini 2.5 Flash or deterministic economist model)
  - PostgreSQL / SQLite persistence (`api/database.py`) with optional Firestore sync (`api/firestore_db.py`)
  - HS256 JWT authentication with issuer/audience/jti & active DB verification (`api/auth.py`)
- **Frontend (`frontend/`):** Static modular HTML, CSS, and vanilla JS served via `@vercel/static`.
  - Pages: `index.html`, `app.html` (analysis & K-Means map workbench), `dashboard.html`, `admin.html`, `about.html`, `contact.html`, `login.html`, `register.html`, `privacy.html`, `terms.html`, `404.html`
  - Design system: `frontend/css/{tokens,base,layout,components}.css` (ink-graphite neutral ramp, cartographic teal `#0E7490` / `#2DD4BF` accent, balanced Liquid Glass optical layers)
  - Core JS: `frontend/js/{api,auth,dom,theme,shell,displacement-utils,glass-element}.js`
- **Data & ML Lab:**
  - `scripts/data_processor.py`: Processes Overture Maps POIs, transit GeoJSON, and rent CSV into `api/localities.json` (4,345 H3 resolution-8 hexagons).
  - `scripts/migrate_to_postgres.py`: Atomic single-transaction PostgreSQL localities loader (`--confirm`).
  - `ml_lab/`: Training benchmark (`train_hedonic_rent_model.py`), inference demo (`predict_sample.py`), and `evaluation_report.json`.

## Key API Endpoints

| Method & Path | Auth | Purpose |
| :--- | :--- | :--- |
| `GET /health`, `GET /api/health` | Public | Health check & dataset load state |
| `GET /api/localities` | Public | List all 4,345 Chennai H3 localities |
| `GET /api/criteria` | Public | Scoring criteria metadata |
| `POST /api/analyze` | Public | Rank localities with linked weights & ML fair rent |
| `GET /api/analyze/preset/{preset_name}` | Public | Preset scoring (`balanced`, `budget`, `foot_traffic`, `low_competition`) |
| `POST /api/ai/due-diligence` | Public | Commercial feasibility memo (server-verified locality metrics) |
| `GET /api/ml/clusters`, `/map`, `/{id}` | Public | 5 K-Means spatial archetypes (`Commercial Hub`, `Residential Zone`, `Transit Corridor`, `Emerging Area`, `Premium District`) |
| `GET /api/ml/smart-weights`, `/{business_type}` | Public | ML-calibrated weights per business vertical |
| `GET /api/ml/predict-rent/{locality_id}` | Public | Hedonic fair rent & blended arbitrage estimate |
| `GET /api/ml/personalized` | Bearer | Content-based recommendations from user history |
| `POST /api/auth/register`, `/login` | Public | Account creation & JWT authentication |
| `GET /api/user/profile`, `/searches`, `/preferences`, `/favorites` | Bearer | Saved user workspace data |
| `POST /api/user/save-search`, `/preferences`, `/favorites` | Bearer | Persist user records |
| `DELETE /api/user/favorites/{favorite_id}` | Bearer | Owner-verified favorite removal |
| `POST /api/contact` | Public | Submit contact form inquiry |
| `GET /api/contact` | Admin | Retrieve contact form submissions |
| `GET /api/admin/users`, `/stats` | Admin | User directory & operational metrics |
| `POST /api/admin/users/{user_id}/deactivate`, `/activate` | Admin | Account status management |

## Local Setup

1. Install dependencies (Python 3.11+):
   ```powershell
   python -m venv .venv
   .venv\Scripts\pip install -r requirements-dev.txt
   ```
2. Configure environment variables (`.env` or shell):
   - `LOCUS_SECRET_KEY`: Random 32+ character JWT signing secret (required for persistent sessions)
   - `LOCUS_ADMIN_EMAIL`, `LOCUS_ADMIN_PASSWORD`: Initial administrator credentials
   - `DATABASE_URL` (optional): PostgreSQL connection string (otherwise uses local SQLite)
   - `GOOGLE_MAPS_API_KEY` (optional): Places API (New) telemetry
   - `FIREBASE_PROJECT_ID`, `FIREBASE_API_KEY` (optional): Firestore sync
   - `GEMINI_API_KEY` (optional): Live Gemini Flash underwriting memos
3. Start backend and frontend locally:
   - Run `START.bat` on Windows, or launch `uvicorn index:app --port 8000` in `api/` and `python -m http.server 8080` in `frontend/`.
4. Run isolated tests:
   ```powershell
   .venv\Scripts\python -m pytest -v
   ```
