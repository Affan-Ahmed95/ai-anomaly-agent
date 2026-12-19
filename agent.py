"""AI Anomaly Agent - Steps 2-5: Cleaning, detection, summary, email alert, and logging."""

import json
from pathlib import Path

import pandas as pd

from notifier import DEFAULT_LOG_FILE, DEFAULT_PREVIEW_FILE, send_alert
from summarizer import DEFAULT_SUMMARY_FILE, generate_business_summary

DATA_FILE = Path(__file__).resolve().parent / "daily_business_metrics.xlsx"
OUTPUT_JSON = Path(__file__).resolve().parent / "detected_anomalies.json"
KEY_METRICS = [
    "Revenue",
    "Orders",
    "Conversion_Rate",
    "Traffic",
    "Ad_Cost",
    "Refunds",
]
CURRENCY_METRICS = {"Revenue", "Ad_Cost", "Refunds"}
COUNT_METRICS = {"Orders", "Traffic"}
RATE_METRICS = {"Conversion_Rate"}

# Anomaly detection thresholds
PCT_CHANGE_WARNING = 25.0
PCT_CHANGE_CRITICAL = 50.0
Z_SCORE_WARNING = 2.0
Z_SCORE_CRITICAL = 3.0

# Business-impact mapping by metric and direction.
# Ad_Cost is NEUTRAL in isolation because spend changes depend on campaign intent & ROAS.
SENTIMENT_RULES = {
    "Revenue": {"SPIKE": "GOOD", "DROP": "BAD"},
    "Orders": {"SPIKE": "GOOD", "DROP": "BAD"},
    "Conversion_Rate": {"SPIKE": "GOOD", "DROP": "BAD"},
    "Traffic": {"SPIKE": "GOOD", "DROP": "BAD"},
    "Ad_Cost": {"SPIKE": "NEUTRAL", "DROP": "NEUTRAL"},
    "Refunds": {"SPIKE": "BAD", "DROP": "GOOD"},
}


def load_data(file_path: Path) -> pd.DataFrame:
    """Read the Excel dataset, parse dates, and sort ascending."""
    df = pd.read_excel(file_path)
    df["Date"] = pd.to_datetime(df["Date"])
    df = df.sort_values("Date", ascending=True).reset_index(drop=True)
    return df


def report_missing_values(df: pd.DataFrame, label: str = "Missing Values Before Cleaning") -> None:
    """Print missing/blank value counts per column."""
    missing = df.isna().sum()
    print(f"=== {label} ===")
    for col, count in missing.items():
        print(f"  {col:<18}: {count}")
    print(f"  {'Total':<18}: {int(missing.sum())}\n")


def clean_numeric_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Fill missing numeric values via linear interpolation with forward-fill fallback."""
    cleaned = df.copy()
    numeric_cols = cleaned.select_dtypes(include="number").columns.tolist()
    cleaned[numeric_cols] = (
        cleaned[numeric_cols]
        .interpolate(method="linear")
        .ffill()
        .bfill()
    )
    return cleaned


def compute_baselines(df: pd.DataFrame, metrics: list[str], window: int = 7, min_periods: int = 3) -> pd.DataFrame:
    """Add prior-window rolling mean, median, std, % change vs. median, and Z-score columns."""
    result = df.copy()
    for metric in metrics:
        shifted = result[metric].shift(1)
        rolling = shifted.rolling(window=window, min_periods=min_periods)

        mean_col = f"{metric}_rolling_mean"
        median_col = f"{metric}_rolling_median"
        std_col = f"{metric}_rolling_std"
        pct_change_col = f"{metric}_pct_change"
        z_score_col = f"{metric}_z_score"

        result[mean_col] = rolling.mean()
        # Rolling median is more robust than mean when consecutive anomalies occur,
        # because a single extreme day in the lookback window won't skew the baseline
        # as heavily and mask the anomaly on the following day.
        result[median_col] = rolling.median()
        result[std_col] = rolling.std()

        result[pct_change_col] = (
            (result[metric] - result[median_col]) / result[median_col].where(result[median_col] != 0)
        ) * 100

        safe_std = result[std_col].where(result[std_col] > 0)
        result[z_score_col] = ((result[metric] - result[mean_col]) / safe_std).fillna(0.0)
    return result


def _round_metric(metric: str, value: float) -> float:
    """Round metric values cleanly for JSON serialization."""
    if metric in RATE_METRICS:
        return round(float(value), 4)
    return round(float(value), 2)


def detect_anomalies(
    df: pd.DataFrame,
    metrics: list[str] = KEY_METRICS,
    days: int = 2,
) -> dict[str, list[dict]]:
    """Flag anomalies in the latest N days using % change (vs. median) and Z-score.

    A metric is flagged if either:
      - |pct_change vs. rolling median| > 25%, OR
      - |z_score vs. rolling mean/std| > 2.0
    """
    latest = df.tail(days)
    anomalies_by_date: dict[str, list[dict]] = {}

    for _, row in latest.iterrows():
        date_str = row["Date"].strftime("%Y-%m-%d")
        flagged: list[dict] = []

        for metric in metrics:
            actual = float(row[metric])
            baseline_mean = float(row[f"{metric}_rolling_mean"])
            baseline_median = float(row[f"{metric}_rolling_median"])
            rolling_std_raw = row[f"{metric}_rolling_std"]
            rolling_std = 0.0 if pd.isna(rolling_std_raw) else float(rolling_std_raw)

            if baseline_median == 0 or pd.isna(row[f"{metric}_pct_change"]):
                pct_change = 0.0
            else:
                pct_change = float(row[f"{metric}_pct_change"])

            # Division-by-zero guard for Z-score
            if rolling_std == 0:
                z_score = 0.0
            else:
                z_score = (actual - baseline_mean) / rolling_std

            triggers: list[str] = []
            if abs(pct_change) > PCT_CHANGE_WARNING:
                triggers.append("pct_change")
            if abs(z_score) > Z_SCORE_WARNING:
                triggers.append("z_score")

            if not triggers:
                continue

            direction = "SPIKE" if actual >= baseline_median else "DROP"
            severity = (
                "CRITICAL"
                if abs(pct_change) >= PCT_CHANGE_CRITICAL or abs(z_score) >= Z_SCORE_CRITICAL
                else "WARNING"
            )
            sentiment = SENTIMENT_RULES.get(metric, {}).get(direction, "NEUTRAL")

            flagged.append(
                {
                    "metric": metric,
                    "actual": _round_metric(metric, actual),
                    "baseline_median": _round_metric(metric, baseline_median),
                    "baseline_mean": _round_metric(metric, baseline_mean),
                    "rolling_std": _round_metric(metric, rolling_std),
                    "pct_change": round(pct_change, 2),
                    "z_score": round(z_score, 2),
                    "direction": direction,
                    "severity": severity,
                    "sentiment": sentiment,
                    "triggers": triggers,
                }
            )

        anomalies_by_date[date_str] = flagged

    return anomalies_by_date


def save_anomalies_json(anomalies_by_date: dict[str, list[dict]], output_path: Path) -> None:
    """Persist detected anomalies cleanly by date for Step 4."""
    payload = {
        "source_file": DATA_FILE.name,
        "rolling_window_days": 7,
        "thresholds": {
            "pct_change_warning": PCT_CHANGE_WARNING,
            "pct_change_critical": PCT_CHANGE_CRITICAL,
            "z_score_warning": Z_SCORE_WARNING,
            "z_score_critical": Z_SCORE_CRITICAL,
        },
        "anomalies_by_date": anomalies_by_date,
    }
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def format_value(metric: str, value: float, is_baseline: bool = False) -> str:
    """Format a metric value for readable terminal output."""
    if metric in CURRENCY_METRICS:
        return f"${value:,.2f}"
    if metric in RATE_METRICS:
        return f"{value * 100:.2f}%"
    if metric in COUNT_METRICS:
        return f"{value:,.1f}" if is_baseline else f"{value:,.0f}"
    return f"{value:,.2f}"


def print_anomaly_report(anomalies_by_date: dict[str, list[dict]]) -> None:
    """Print a clean anomaly detection report for each analyzed date."""
    print("=== Anomaly Detection Report (Latest 2 Days) ===")
    header = (
        f"{'Metric':<17} {'Actual':>12} {'Baseline (Med)':>15} {'% Change':>10} "
        f"{'Z-Score':>9} {'Severity':<10} {'Direction':<10} {'Impact':<8}"
    )
    divider = "-" * len(header)

    for date_str, items in anomalies_by_date.items():
        print(f"\nDate: {date_str} ({len(items)} anomalies flagged)")
        if not items:
            print("  No anomalies detected.")
            continue
        print(divider)
        print(header)
        print(divider)
        for item in items:
            metric = item["metric"]
            actual_str = format_value(metric, item["actual"], is_baseline=False)
            baseline_str = format_value(metric, item["baseline_median"], is_baseline=True)
            pct_str = f"{item['pct_change']:+.1f}%"
            z_str = f"{item['z_score']:+.2f}"
            print(
                f"{metric:<17} {actual_str:>12} {baseline_str:>15} {pct_str:>10} "
                f"{z_str:>9} {item['severity']:<10} {item['direction']:<10} {item['sentiment']:<8}"
            )
        print(divider)


def main() -> None:
    df = load_data(DATA_FILE)
    report_missing_values(df, label="Missing Values Before Cleaning")

    df = clean_numeric_columns(df)
    remaining_nulls = int(df.isna().sum().sum())
    print(f"Remaining missing values after cleaning: {remaining_nulls}\n")

    df = compute_baselines(df, KEY_METRICS, window=7, min_periods=3)
    anomalies_by_date = detect_anomalies(df, KEY_METRICS, days=2)

    save_anomalies_json(anomalies_by_date, OUTPUT_JSON)
    print_anomaly_report(anomalies_by_date)
    print(f"\nSaved flagged anomalies to {OUTPUT_JSON}\n")

    summary = generate_business_summary(OUTPUT_JSON, DEFAULT_SUMMARY_FILE)
    print(summary)
    print(f"\nSaved executive summary to {DEFAULT_SUMMARY_FILE}\n")

    send_alert(
        anomalies_json_path=OUTPUT_JSON,
        summary_text_path=DEFAULT_SUMMARY_FILE,
        preview_html_path=DEFAULT_PREVIEW_FILE,
        log_csv_path=DEFAULT_LOG_FILE,
    )


if __name__ == "__main__":
    main()
