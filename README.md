# Agro-Meteorological Evapotranspiration Analytics & Seasonal Regime System (ICRISAT Patancheru)

* **Topic ID:** `AGR-01` (Pillar 2: Smart Agriculture — Evapotranspiration Rates)
* **Student:** Gabriel Nico G. Atienza (`1242`) — BS Electronics Engineering, TUP Manila
* **Course & Instructor:** Computer Programming 1 (AY 2026–2027) | Engr. Gilfred Allen M. Madrigal
* **Repository:** `EDS_1242_Atienza` (Public web deployment is optional; designed for local evaluation)

---

## 1. Dataset Provenance, License, Variables & Unique Filter

* **Dataset Title & URL:** [Kaggle — Daily Weather Data: 40 Years (ICRISAT Patancheru, Hyderabad)](https://www.kaggle.com/datasets/sulphatet/daily-weather-data-40-years)
* **License & Redistribution:** Open Database License (ODbL). Redistribution is permitted; the converted dataset (`data/ICRISAT Weather 1978 to 2018.csv`, ~1.2 MB) and cleaned subset (`data/cleaned_agr01_icrisat.csv`) are included directly in `data/`, well within GitHub's 100 MB file limit.
* **Acquisition & Subset Instructions (Manual Re-Download):**
  1. Download the archive from the Kaggle URL above and convert the worksheet to CSV as `data/ICRISAT Weather 1978 to 2018.csv`.
  2. Apply the unique subset filter (`Station == 'ICRISAT'` and `Year BETWEEN 2014 AND 2018`), retaining **$n = 1,704$** validated daily records.
* **Variables & Units:**
  * *Measured:* `Station`, `Date` (`YYYY-MM-DD`), `MaxT` ($^\circ\text{C}$), `MinT` ($^\circ\text{C}$), `RH1` ($\%$), `RH2` ($\%$), `Wind` ($\text{km/h}$), `Rain` ($\text{mm}$), `SSH` ($\text{hrs}$), `Evap` ($\text{mm}$), `Radiation` ($\text{MJ/m}^2\text{/day}$), `FAO56_ET` ($\text{mm/day}$).
  * *Derived:* `MeanT` ($^\circ\text{C}$), `VPD_kPa` (FAO-56 Vapor Pressure Deficit, $\text{kPa}$), and `Season_Group` (`Dry Season (Nov–May)` vs. `Monsoon / Wet Season (Jun–Oct)`).

---

## 2. Components Retained from Activity 10 & New Features

* **Retained from Activity 10:** Modular Flask entry point (`app.py`), SQLAlchemy user persistence (`models.py`), `Flask-WTF` validated forms with CSRF protection (`forms.py`), shared Jinja2 layout (`templates/base.html`), Werkzeug password hashing, and `@login_required` session protection (`Flask-Login`).
* **New Project Extensions:**
  * **Automated 8-Stage Pipeline (`analysis/pipeline.py`):** Loads, standardizes, filters (`2014–2018`), deduplicates, validates physical bounds, imputes missing values, and computes NumPy sample statistics (`ddof=1`), adjusted Fisher-Pearson skewness ($G_1$), $1.5 \times \text{IQR}$ outlier flags, Pearson correlations, and seasonal comparisons.
  * **Animated Authentication Pages:** Distinct CSS/SVG keyframe animations for Sign Up (`/register`), Sign In (`/login`), and `POST`-only Sign Out (`/logout`).
  * **Protected Research Views & Exports:** `/dashboard`, `/dataset`, `POST /run-analysis`, and access-controlled `/outputs/...` routes serving 3 static PNG plots (`outputs/static/`), 2 playable HTML animations (`outputs/animations/`), and summary tables (`outputs/tables/`).

---

## 3. Environment Setup, Secret Key & Database Initialization

1. **Clone the repository and activate a virtual environment:**
   ```powershell
   git clone https://github.com/<your-username>/EDS_1242_Atienza.git
   cd EDS_1242_Atienza
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Configure the Flask secret key:**
   Copy `.env.example` to `.env` (or set `FLASK_SECRET_KEY` in PowerShell) before starting the app:
   ```powershell
   python -c "import secrets; print('FLASK_SECRET_KEY=' + secrets.token_hex(32))" > .env
   $env:FLASK_SECRET_KEY = "replace-with-your-own-random-secret-key"
   ```

3. **Initialize the empty account database and launch:**
   `instance/research_app.db` is excluded via `.gitignore` and is automatically created with an empty `users` table when `app.py` runs:
   ```powershell
   python app.py
   ```
   Open **`http://127.0.0.1:5000/`** in your browser.

---

## 4. Evaluator Usage: Registration, Analysis Regeneration & Playback

* **Account Registration & Session Security:** Open **Sign Up** (`/register`), enter a full name, unique email, and matching password (minimum 6 characters), then sign in at **Sign In** (`/login`). Click **Sign Out** (`POST /logout`) to end the session and verify `/dashboard` and `/outputs/...` redirect back to `/login`.
* **Analysis Regeneration:** On **Research Dashboard** (`/dashboard`), select `2014–2018` and click **Run / Refresh Analysis Pipeline** (`POST /run-analysis`)—or run `python -c "from analysis.pipeline import run_full_pipeline; run_full_pipeline()"`—to re-execute all 8 stages and overwrite `data/cleaned_agr01_icrisat.csv` and `outputs/`.
* **Visualization Playback:** View all 3 static PNG charts directly on `/dashboard`, and use the embedded **Play / Pause** buttons and frame sliders on both interactive HTML animations (`anim1_monthly_et_plotly.html` and `anim2_chronological_et_matplotlib.html`).

---

## 5. Known Limitations

* **Single-Station Reference Basis:** Data represents standardized grass reference evapotranspiration (`FAO56_ET`) from one semi-arid station (Patancheru, India) without crop-specific coefficients ($K_c$) or soil-moisture sensors.
* **Correlation vs. Causation:** Reported Pearson $r$ coefficients quantify linear association within the 2014–2018 subset and do not isolate individual aerodynamic or radiative drivers.
* **Regeneration Runtime & Local SQLite Concurrency:** Full animation regeneration takes ~41 seconds on manual refresh (cached in `outputs/tables/summary_results.json` between runs), and SQLite's file-level locking targets local single-user evaluation.