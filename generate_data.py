"""Generate a 30-day synthetic daily e-commerce dataset with anomalies and missing values."""

from datetime import date, timedelta
from pathlib import Path
import random

import numpy as np
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill


def generate_dataset(num_days: int = 30, seed: int = 42) -> pd.DataFrame:
    """Create a 30-day daily e-commerce metrics DataFrame.

    - Days 1-28: Normal baseline with mild day-of-week variation and random noise.
    - Days 29-30: Clear anomalies (high Traffic/Ad_Cost, sharp drop in
      Conversion_Rate, Orders, and Revenue, plus a spike in Refunds).
    - Includes 2 blank cells earlier in the month for data-cleaning tests.
    """
    rng = random.Random(seed)
    end_date = date(2026, 12, 19)
    start_date = end_date - timedelta(days=num_days - 1)

    rows = []
    for i in range(num_days):
        current_date = start_date + timedelta(days=i)
        is_weekend = current_date.weekday() >= 5

        if i < num_days - 2:
            # Normal operating days
            base_traffic = 12800 if is_weekend else 11200
            traffic = int(round(rng.gauss(base_traffic, 700)))
            traffic = max(9200, traffic)

            target_conv = rng.gauss(0.0315, 0.0022)
            target_conv = min(max(target_conv, 0.0255), 0.0375)

            orders = int(round(traffic * target_conv))
            conv_rate = round(orders / traffic, 4)

            aov = rng.gauss(82.0, 3.5)
            revenue = round(orders * aov, 2)

            # Ad cost tracks traffic roughly with some variation (~$0.27-$0.32 per visit)
            ad_cost = round(traffic * rng.uniform(0.26, 0.32), 2)

            # Normal refunds: ~1.8% to 3.0% of revenue
            refunds = round(revenue * rng.uniform(0.018, 0.030), 2)

        elif i == num_days - 2:
            # Anomaly Day 1: Checkout issue begins during high-traffic campaign
            traffic = 16850
            orders = 160
            conv_rate = round(orders / traffic, 4)  # ~0.0095 (0.95%)
            revenue = round(orders * 80.75, 2)      # ~$12,920.00
            ad_cost = 5420.00
            refunds = 4185.50

        else:
            # Anomaly Day 2: Worsening outage + refund wave
            traffic = 18240
            orders = 131
            conv_rate = round(orders / traffic, 4)  # ~0.0072 (0.72%)
            revenue = round(orders * 78.90, 2)      # ~$10,335.90
            ad_cost = 5890.00
            refunds = 5675.25

        rows.append(
            {
                "Date": current_date,
                "Revenue": revenue,
                "Orders": orders,
                "Conversion_Rate": conv_rate,
                "Traffic": traffic,
                "Ad_Cost": ad_cost,
                "Refunds": refunds,
            }
        )

    df = pd.DataFrame(rows)

    # Inject 2 missing/blank cells earlier in the month for data cleaning tests
    df.loc[6, "Conversion_Rate"] = np.nan   # Day 7
    df.loc[17, "Ad_Cost"] = np.nan          # Day 18

    return df


def save_to_excel(df: pd.DataFrame, output_path: Path) -> None:
    """Save the dataset to a cleanly formatted Excel workbook."""
    sheet_name = "Daily Metrics"
    with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name=sheet_name, index=False)
        ws = writer.sheets[sheet_name]

        # Style header row
        header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")

        # Apply readable number formats
        formats = {
            "A": "YYYY-MM-DD",    # Date
            "B": "$#,##0.00",     # Revenue
            "C": "#,##0",         # Orders
            "D": "0.00%",         # Conversion_Rate
            "E": "#,##0",         # Traffic
            "F": "$#,##0.00",     # Ad_Cost
            "G": "$#,##0.00",     # Refunds
        }
        for col_letter, num_fmt in formats.items():
            for row in range(2, len(df) + 2):
                ws[f"{col_letter}{row}"].number_format = num_fmt

        # Auto-size column widths with comfortable padding
        widths = {
            "A": 14,
            "B": 15,
            "C": 10,
            "D": 18,
            "E": 12,
            "F": 14,
            "G": 14,
        }
        for col_letter, width in widths.items():
            ws.column_dimensions[col_letter].width = width

        ws.freeze_panes = "A2"


def main() -> None:
    output_path = Path(__file__).resolve().parent / "daily_business_metrics.xlsx"
    df = generate_dataset(num_days=30, seed=42)
    save_to_excel(df, output_path)
    print(f"Saved {len(df)} rows to {output_path}")


if __name__ == "__main__":
    main()
