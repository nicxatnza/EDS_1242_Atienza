import json
import os
import time
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
import plotly.express as px


REQUIRED_COLUMNS = [
    "Station",
    "Date",
    "MaxT",
    "MinT",
    "RH1",
    "RH2",
    "Wind",
    "Rain",
    "SSH",
    "Evap",
    "Radiation",
    "FAO56_ET",
]

MONTH_NAMES = {
    1: "01-Jan", 2: "02-Feb", 3: "03-Mar", 4: "04-Apr",
    5: "05-May", 6: "06-Jun", 7: "07-Jul", 8: "08-Aug",
    9: "09-Sep", 10: "10-Oct", 11: "11-Nov", 12: "12-Dec",
}


class PipelineValidationError(Exception):
    """Raised when input files, required columns, or subset thresholds fail validation."""


def load_dataset(filepath: str) -> pd.DataFrame:
    """Stage 1: Load ICRISAT CSV dataset and verify required columns exist."""
    if not os.path.exists(filepath):
        raise PipelineValidationError(f"Dataset file not found at '{filepath}'.")

    try:
        df = pd.read_csv(filepath)
    except Exception as exc:
        raise PipelineValidationError(f"Unable to parse CSV dataset: {exc}") from exc

    if df.empty:
        raise PipelineValidationError("The dataset file is empty.")

    df.columns = [str(c).strip() for c in df.columns]
    missing_cols = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing_cols:
        raise PipelineValidationError(f"Missing required columns: {', '.join(missing_cols)}")

    return df.copy()


def compute_fao56_vpd(
    max_t: np.ndarray,
    min_t: np.ndarray,
    rh1: np.ndarray,
    rh2: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Derive daily mean air temperature (C) and FAO-56 mean Vapor Pressure Deficit VPD (kPa)
    from daily Tmax, Tmin, morning RH1, and afternoon RH2 (Allen et al., 1998, Eq. 11-17).
    """
    t_mean = (max_t + min_t) / 2.0
    e_tmax = 0.6108 * np.exp((17.27 * max_t) / (max_t + 237.3))
    e_tmin = 0.6108 * np.exp((17.27 * min_t) / (min_t + 237.3))
    es = (e_tmax + e_tmin) / 2.0
    ea = (e_tmin * (rh1 / 100.0) + e_tmax * (rh2 / 100.0)) / 2.0
    vpd = np.maximum(0.0, es - ea)
    return np.round(t_mean, 3), np.round(vpd, 4)


def standardize_data(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Stage 2: Parse M/D/YYYY dates, coerce numeric telemetry fields, and log conversion issues."""
    work = df.copy()
    numeric_cols = ["MaxT", "MinT", "RH1", "RH2", "Wind", "Rain", "SSH", "Evap", "Radiation", "FAO56_ET"]

    conversion_failures = 0
    for col in numeric_cols:
        before_na = int(work[col].isna().sum())
        work[col] = pd.to_numeric(work[col], errors="coerce")
        after_na = int(work[col].isna().sum())
        conversion_failures += max(0, after_na - before_na)

    work["Date"] = pd.to_datetime(work["Date"], format="mixed", dayfirst=False, errors="coerce")
    invalid_dates = int(work["Date"].isna().sum())
    work = work.dropna(subset=["Date"]).copy()
    work["Station"] = work["Station"].astype(str).str.strip().str.upper()

    diagnostics = {
        "raw_total_rows": int(len(df)),
        "conversion_failures": int(conversion_failures),
        "invalid_dates_dropped": int(invalid_dates),
    }
    return work, diagnostics


def apply_unique_filter(
    df: pd.DataFrame,
    period_window: str = "2014-2018",
) -> tuple[pd.DataFrame, dict]:
    """Stage 3: Apply the approved unique filter for AGR-01 (Station == 'ICRISAT' and 5-year window)."""
    if period_window == "2009-2013":
        start_year, end_year = 2009, 2013
    else:
        period_window = "2014-2018"
        start_year, end_year = 2014, 2018

    step1 = df[df["Station"] == "ICRISAT"].copy()
    after_station = int(len(step1))

    step2 = step1[(step1["Date"].dt.year >= start_year) & (step1["Date"].dt.year <= end_year)].copy()
    after_period = int(len(step2))

    if step2.empty:
        raise PipelineValidationError(
            f"Unique filter (Station == 'ICRISAT', Years {start_year}–{end_year}) returned 0 rows."
        )

    filter_meta = {
        "period_window": period_window,
        "start_year": start_year,
        "end_year": end_year,
        "rows_after_station_filter": after_station,
        "rows_after_period_filter": after_period,
        "filter_rule": f"Station == 'ICRISAT' AND Year BETWEEN {start_year} AND {end_year}",
    }
    return step2, filter_meta


def clean_dataset(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Stage 4: Deduplicate dates, validate physical bounds, impute gaps, and derive VPD & season groups."""
    work = df.sort_values("Date").copy()

    before_dedup = int(len(work))
    work = work.drop_duplicates(subset=["Date", "Station"], keep="first").copy()
    duplicates_removed = before_dedup - int(len(work))

    # Flag physically impossible meteorological values before imputation
    invalid_mask = (
        (work["MaxT"] < -5.0) | (work["MaxT"] > 55.0)
        | (work["MinT"] < -10.0) | (work["MinT"] > 45.0)
        | (work["RH1"] < 0.0) | (work["RH1"] > 100.0)
        | (work["RH2"] < 0.0) | (work["RH2"] > 100.0)
        | (work["Wind"] < 0.0) | (work["Wind"] > 120.0)
        | (work["Radiation"] < 0.0) | (work["Radiation"] > 40.0)
        | (work["FAO56_ET"] < 0.0) | (work["FAO56_ET"] > 20.0)
    )
    out_of_bounds_flagged = int(invalid_mask.sum())

    numeric_cols = ["MaxT", "MinT", "RH1", "RH2", "Wind", "Rain", "SSH", "Evap", "Radiation", "FAO56_ET"]
    work.loc[invalid_mask, numeric_cols] = np.nan

    missing_values_found = int(work[numeric_cols].isna().sum().sum())
    for col in numeric_cols:
        if col == "Rain":
            work[col] = work[col].fillna(0.0)
        else:
            work[col] = work[col].interpolate(method="linear", limit_direction="both")
            work[col] = work[col].fillna(work[col].median())

    t_mean_arr, vpd_arr = compute_fao56_vpd(
        work["MaxT"].to_numpy(dtype=float),
        work["MinT"].to_numpy(dtype=float),
        work["RH1"].to_numpy(dtype=float),
        work["RH2"].to_numpy(dtype=float),
    )
    work["MeanT"] = t_mean_arr
    work["VPD_kPa"] = vpd_arr
    work["Month"] = work["Date"].dt.month
    work["Month_Label"] = work["Month"].map(MONTH_NAMES)
    work["Year_Month"] = work["Date"].dt.strftime("%Y-%m")
    work["Season_Group"] = np.where(
        work["Month"].isin([6, 7, 8, 9, 10]),
        "Monsoon / Wet Season (Jun–Oct)",
        "Dry Season (Nov–May)",
    )

    if len(work) < 30:
        raise PipelineValidationError("Insufficient valid observations (< 30 days) after cleaning.")

    cleaning_summary = {
        "duplicates_removed": int(duplicates_removed),
        "out_of_bounds_values_flagged": int(out_of_bounds_flagged),
        "missing_values_imputed": int(missing_values_found),
        "imputation_rule": "Linear temporal interpolation for continuous weather variables (0.0 mm for missing Rain) with median fallback",
        "final_row_count": int(len(work)),
    }
    return work, cleaning_summary


def _variable_summary(arr: np.ndarray, unit: str) -> dict:
    """Compute sample descriptive, distribution, and 1.5*IQR outlier metrics using NumPy."""
    n = int(arr.size)
    mean_val = float(np.mean(arr))
    median_val = float(np.median(arr))
    std_val = float(np.std(arr, ddof=1))
    var_val = float(np.var(arr, ddof=1))
    q1 = float(np.percentile(arr, 25))
    q3 = float(np.percentile(arr, 75))
    iqr_val = q3 - q1
    range_val = float(np.max(arr) - np.min(arr))

    if n > 2 and std_val > 0:
        m3 = float(np.mean(((arr - mean_val) / std_val) ** 3))
        skewness = (np.sqrt(n * (n - 1)) / (n - 2)) * m3
    else:
        skewness = 0.0

    lower_fence = q1 - 1.5 * iqr_val
    upper_fence = q3 + 1.5 * iqr_val
    outlier_mask = (arr < lower_fence) | (arr > upper_fence)

    return {
        "unit": unit,
        "count": n,
        "mean": round(mean_val, 4),
        "median": round(median_val, 4),
        "std": round(std_val, 4),
        "variance": round(var_val, 4),
        "range": round(range_val, 4),
        "q1": round(q1, 4),
        "q3": round(q3, 4),
        "iqr": round(iqr_val, 4),
        "skewness": round(float(skewness), 4),
        "iqr_lower_fence": round(lower_fence, 4),
        "iqr_upper_fence": round(upper_fence, 4),
        "outliers_flagged": int(np.sum(outlier_mask)),
    }


def compute_engineering_analytics(df: pd.DataFrame) -> dict:
    """Stage 5: Compute descriptive stats, distribution shape, outliers, correlations, and seasonal groups."""
    et0 = df["FAO56_ET"].to_numpy(dtype=float)
    rad = df["Radiation"].to_numpy(dtype=float)
    vpd = df["VPD_kPa"].to_numpy(dtype=float)
    tmax = df["MaxT"].to_numpy(dtype=float)
    wind = df["Wind"].to_numpy(dtype=float)

    variables = {
        "FAO-56 Reference ET (FAO56_ET)": _variable_summary(et0, "mm/day"),
        "Solar Radiation (Radiation)": _variable_summary(rad, "MJ/m²/day"),
        "Vapor Pressure Deficit (Derived VPD)": _variable_summary(vpd, "kPa"),
        "Maximum Air Temperature (MaxT)": _variable_summary(tmax, "°C"),
        "Wind Speed (Wind)": _variable_summary(wind, "km/h"),
    }

    r_rad_et0 = float(np.corrcoef(rad, et0)[0, 1]) if np.std(rad, ddof=1) > 0 and np.std(et0, ddof=1) > 0 else 0.0
    r_vpd_et0 = float(np.corrcoef(vpd, et0)[0, 1]) if np.std(vpd, ddof=1) > 0 and np.std(et0, ddof=1) > 0 else 0.0
    r_tmax_et0 = float(np.corrcoef(tmax, et0)[0, 1]) if np.std(tmax, ddof=1) > 0 and np.std(et0, ddof=1) > 0 else 0.0

    groups = {}
    for label in ["Dry Season (Nov–May)", "Monsoon / Wet Season (Jun–Oct)"]:
        sub = df[df["Season_Group"] == label]["FAO56_ET"].to_numpy(dtype=float)
        if sub.size > 1:
            groups[label] = _variable_summary(sub, "mm/day")

    return {
        "conventions": {
            "variance_std_basis": "Sample statistics (NumPy ddof=1)",
            "skewness_definition": "Adjusted Fisher-Pearson sample skewness G1",
            "outlier_rule": "1.5 * IQR rule (flagged and retained as valid hot-season evapotranspiration spikes)",
            "correlation_method": "Pearson linear correlation coefficient r",
        },
        "variables": variables,
        "correlations": {
            "radiation_vs_et0_r": round(r_rad_et0, 4),
            "vpd_vs_et0_r": round(r_vpd_et0, 4),
            "tmax_vs_et0_r": round(r_tmax_et0, 4),
        },
        "group_comparison": groups,
    }


def generate_visualizations(
    df: pd.DataFrame,
    analytics: dict,
    static_dir: str,
    anim_dir: str,
    period_window: str,
) -> dict:
    """Stage 6: Generate 3 static PNG charts and 2 self-contained playable HTML animations."""
    os.makedirs(static_dir, exist_ok=True)
    os.makedirs(anim_dir, exist_ok=True)

    et0_stats = analytics["variables"]["FAO-56 Reference ET (FAO56_ET)"]
    r_rad = analytics["correlations"]["radiation_vs_et0_r"]

    # --- Static Graph 1: Histogram of Daily FAO56_ET ---
    fig1_path = os.path.join(static_dir, "fig1_et_distribution.png")
    fig, ax = plt.subplots(figsize=(8.4, 4.6), dpi=150)
    ax.hist(df["FAO56_ET"], bins=26, color="#2D6A4F", edgecolor="#1B4332", alpha=0.88)
    ax.axvline(et0_stats["mean"], color="#D97706", linestyle="--", linewidth=2, label=f"Sample Mean = {et0_stats['mean']:.2f} mm/day")
    ax.axvline(et0_stats["median"], color="#1D4ED8", linestyle="-.", linewidth=2, label=f"Median = {et0_stats['median']:.2f} mm/day")
    ax.axvline(et0_stats["iqr_upper_fence"], color="#DC2626", linestyle=":", linewidth=1.8, label=f"Upper IQR Fence = {et0_stats['iqr_upper_fence']:.2f} mm/day")
    ax.set_title(f"Distribution of Daily FAO-56 Reference Evapotranspiration ({period_window})", fontsize=11, fontweight="bold")
    ax.set_xlabel("FAO-56 Reference Evapotranspiration, FAO56_ET (mm/day)")
    ax.set_ylabel("Frequency (Days)")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(frameon=True, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(fig1_path)
    plt.close(fig)

    # --- Static Graph 2: Scatter Plot (Solar Radiation vs FAO56_ET by Season) ---
    fig2_path = os.path.join(static_dir, "fig2_radiation_et_scatter.png")
    fig, ax = plt.subplots(figsize=(8.4, 4.6), dpi=150)
    palette = {
        "Dry Season (Nov–May)": "#D97706",
        "Monsoon / Wet Season (Jun–Oct)": "#2D6A4F",
    }
    for grp, color in palette.items():
        sub = df[df["Season_Group"] == grp]
        ax.scatter(
            sub["Radiation"],
            sub["FAO56_ET"],
            c=color,
            alpha=0.65,
            edgecolors="none",
            s=24,
            label=f"{grp} (n={len(sub)})",
        )

    slope, intercept = np.polyfit(df["Radiation"], df["FAO56_ET"], 1)
    x_line = np.linspace(df["Radiation"].min(), df["Radiation"].max(), 100)
    ax.plot(x_line, slope * x_line + intercept, color="#111827", linestyle="--", linewidth=1.6, label=f"OLS Linear Fit (r = {r_rad:.3f})")
    ax.set_title(f"Solar Radiation vs. Daily FAO56_ET by Season ({period_window})", fontsize=11, fontweight="bold")
    ax.set_xlabel("Incoming Solar Radiation (MJ/m²/day)")
    ax.set_ylabel("FAO-56 Reference Evapotranspiration (mm/day)")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(frameon=True, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(fig2_path)
    plt.close(fig)

    # --- Static Graph 3: Seasonal Comparison Boxplot ---
    fig3_path = os.path.join(static_dir, "fig3_season_comparison_boxplot.png")
    fig, ax = plt.subplots(figsize=(8.4, 4.6), dpi=150)
    grp_labels = ["Dry Season (Nov–May)", "Monsoon / Wet Season (Jun–Oct)"]
    box_data = [df[df["Season_Group"] == g]["FAO56_ET"].to_numpy() for g in grp_labels]
    bp = ax.boxplot(
        box_data,
        tick_labels=["Dry Season\n(Nov–May)", "Monsoon / Wet Season\n(Jun–Oct)"],
        patch_artist=True,
        widths=0.42,
    )
    for patch, color in zip(bp["boxes"], ["#F59E0B", "#52B788"]):
        patch.set_facecolor(color)
        patch.set_alpha(0.82)
    ax.set_title(f"Seasonal Comparison of FAO56_ET: Dry vs. Monsoon Regime ({period_window})", fontsize=11, fontweight="bold")
    ax.set_ylabel("FAO-56 Reference Evapotranspiration (mm/day)")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    fig.tight_layout()
    fig.savefig(fig3_path)
    plt.close(fig)

    # --- Animation 1: Plotly Calendar-Month Progression (01-Jan to 12-Dec) ---
    anim1_path = os.path.join(anim_dir, "anim1_monthly_et_plotly.html")
    anim_df = df.sort_values(["Month", "Date"]).copy()
    anim_df["Date_Str"] = anim_df["Date"].dt.strftime("%Y-%m-%d")
    fig_plotly = px.scatter(
        anim_df,
        x="VPD_kPa",
        y="FAO56_ET",
        animation_frame="Month_Label",
        color="Season_Group",
        size="Radiation",
        hover_data=["Date_Str", "MaxT", "MinT", "RH1", "RH2", "Wind"],
        range_x=[0, max(4.2, float(df["VPD_kPa"].max()) * 1.12)],
        range_y=[0, max(10.5, float(df["FAO56_ET"].max()) * 1.12)],
        labels={
            "VPD_kPa": "Vapor Pressure Deficit, VPD (kPa)",
            "FAO56_ET": "FAO-56 Reference ET (mm/day)",
            "Season_Group": "Seasonal Regime",
        },
        title=f"Seasonal Cycle Animation: VPD vs. FAO56_ET by Calendar Month ({period_window})",
        color_discrete_map={
            "Dry Season (Nov–May)": "#D97706",
            "Monsoon / Wet Season (Jun–Oct)": "#2D6A4F",
        },
    )
    fig_plotly.update_layout(height=480, margin=dict(l=40, r=20, t=55, b=40))
    fig_plotly.write_html(anim1_path, include_plotlyjs=True, full_html=True)

    # --- Animation 2: Matplotlib FuncAnimation Chronological Monthly Trajectory ---
    anim2_path = os.path.join(anim_dir, "anim2_chronological_et_matplotlib.html")
    monthly = (
        df.groupby("Year_Month", as_index=False)
        .agg(mean_et0=("FAO56_ET", "mean"), max_et0=("FAO56_ET", "max"))
        .sort_values("Year_Month")
    )
    ym_labels = monthly["Year_Month"].tolist()
    mean_vals = monthly["mean_et0"].to_numpy()
    max_vals = monthly["max_et0"].to_numpy()
    x_idx = np.arange(len(ym_labels))

    fig_anim, ax_anim = plt.subplots(figsize=(8.4, 4.1), dpi=120)
    ax_anim.set_xlim(-0.5, len(ym_labels) - 0.5)
    ax_anim.set_ylim(0, max(11.0, float(np.max(max_vals)) * 1.15))
    tick_step = max(1, len(ym_labels) // 10)
    ax_anim.set_xticks(x_idx[::tick_step])
    ax_anim.set_xticklabels([ym_labels[i] for i in range(0, len(ym_labels), tick_step)], rotation=30, fontsize=8)
    ax_anim.set_xlabel("Chronological Year-Month (YYYY-MM)")
    ax_anim.set_ylabel("FAO-56 Reference ET (mm/day)")
    ax_anim.set_title(f"Chronological Progression of Monthly Mean & Peak FAO56_ET ({period_window})", fontsize=10.5, fontweight="bold")
    ax_anim.grid(True, linestyle="--", alpha=0.35)

    line_mean, = ax_anim.plot([], [], marker="o", markersize=4, color="#2D6A4F", linewidth=2.0, label="Monthly Mean FAO56_ET (mm/day)")
    line_max, = ax_anim.plot([], [], marker="s", markersize=3.5, linestyle="--", color="#D97706", linewidth=1.6, label="Monthly Peak FAO56_ET (mm/day)")
    ax_anim.legend(loc="upper right", fontsize=8.5)
    fig_anim.tight_layout()

    def update_frame(frame_idx):
        line_mean.set_data(x_idx[: frame_idx + 1], mean_vals[: frame_idx + 1])
        line_max.set_data(x_idx[: frame_idx + 1], max_vals[: frame_idx + 1])
        return line_mean, line_max

    ani = FuncAnimation(fig_anim, update_frame, frames=len(ym_labels), interval=140, blit=True)
    jshtml_str = ani.to_jshtml()
    plt.close(fig_anim)

    with open(anim2_path, "w", encoding="utf-8") as f:
        f.write(jshtml_str)

    return {
        "static_graphs": [
            "fig1_et_distribution.png",
            "fig2_radiation_et_scatter.png",
            "fig3_season_comparison_boxplot.png",
        ],
        "animations": [
            "anim1_monthly_et_plotly.html",
            "anim2_chronological_et_matplotlib.html",
        ],
    }


def run_full_pipeline(
    raw_csv_path: str = "data/ICRISAT Weather 1978 to 2018.csv",
    cleaned_csv_path: str = "data/cleaned_agr01_icrisat.csv",
    static_dir: str = "outputs/static",
    anim_dir: str = "outputs/animations",
    tables_dir: str = "outputs/tables",
    period_window: str = "2014-2018",
) -> dict:
    """Orchestrate all 8 processing stages, export outputs, and measure runtime."""
    t0 = time.perf_counter()

    raw_df = load_dataset(raw_csv_path)
    std_df, std_diag = standardize_data(raw_df)
    filtered_df, filter_meta = apply_unique_filter(std_df, period_window=period_window)
    cleaned_df, clean_summary = clean_dataset(filtered_df)
    analytics = compute_engineering_analytics(cleaned_df)
    viz_files = generate_visualizations(
        cleaned_df,
        analytics,
        static_dir=static_dir,
        anim_dir=anim_dir,
        period_window=filter_meta["period_window"],
    )

    os.makedirs(os.path.dirname(cleaned_csv_path), exist_ok=True)
    os.makedirs(tables_dir, exist_ok=True)

    cleaned_df.to_csv(cleaned_csv_path, index=False)

    stats_rows = []
    for var_name, metrics in analytics["variables"].items():
        row = {"Variable": var_name}
        row.update(metrics)
        stats_rows.append(row)
    pd.DataFrame(stats_rows).to_csv(os.path.join(tables_dir, "descriptive_stats.csv"), index=False)

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    preview_cols = [
        "Date",
        "Station",
        "MaxT",
        "MinT",
        "RH1",
        "RH2",
        "Wind",
        "Radiation",
        "VPD_kPa",
        "FAO56_ET",
        "Season_Group",
    ]
    preview_df = cleaned_df[preview_cols].head(12).copy()
    preview_df["Date"] = preview_df["Date"].dt.strftime("%Y-%m-%d")

    result_payload = {
        "project_title": "Agro-Meteorological Evapotranspiration Analytics & Seasonal Regime System (ICRISAT Patancheru)",
        "topic_id": "AGR-01",
        "pillar": "Pillar 2: Smart Agriculture",
        "dataset_source": "Kaggle: daily weather data: 40 years (ICRISAT Patancheru, Hyderabad — data/ICRISAT Weather 1978 to 2018.csv)",
        "time_range": f"{cleaned_df['Date'].min().strftime('%Y-%m-%d')} to {cleaned_df['Date'].max().strftime('%Y-%m-%d')}",
        "processing_time_ms": elapsed_ms,
        "standardization": std_diag,
        "filter": filter_meta,
        "cleaning": clean_summary,
        "analytics": analytics,
        "visualizations": viz_files,
        "preview_rows": preview_df.to_dict(orient="records"),
    }

    with open(os.path.join(tables_dir, "summary_results.json"), "w", encoding="utf-8") as f:
        json.dump(result_payload, f, indent=2)

    return result_payload