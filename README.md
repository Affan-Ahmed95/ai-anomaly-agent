# AI Anomaly Agent — Automated E-Commerce Monitoring & Executive Alerting

An end-to-end Python monitoring pipeline that ingests daily e-commerce KPIs, cleans missing values, detects multi-metric anomalies using robust rolling baselines, translates raw numbers into plain-English executive briefs, and delivers styled HTML email alerts with full audit logging.

---

## 1. Problem Statement

Static EDA notebooks and manually checked spreadsheets fall short in day-to-day operations:

- **Delayed discovery:** Revenue drops, broken checkouts, or refund waves often go unnoticed until someone remembers to open a dashboard or refresh a pivot table.
- **Data without context:** A spreadsheet row showing `Conversion_Rate = 0.72%` forces a manager to mentally compare prior weeks, cross-reference ad spend, and diagnose whether the issue is traffic quality, checkout failure, or fulfillment.
- **Not built for automation:** One-off notebooks require manual execution and rarely include data cleaning, alert throttling, HTML reporting, or delivery logs.

**AI Anomaly Agent** replaces manual spreadsheet checks with an automated daily pipeline that surfaces *what broke*, *why it likely happened*, and *what the team should do next* — delivered straight to a manager's inbox.

---

## 2. How It Works (Architecture)

```mermaid
flowchart LR
    A["generate_data.py"] --> B["daily_business_metrics.xlsx"]
    B --> C["agent.py\n(Clean + Rolling Baselines\n+ Dual Anomaly Detection)"]
    C --> D["detected_anomalies.json"]
    D --> E["summarizer.py\n(Offline Insight Engine\n+ Optional Gemini LLM Stub)"]
    E --> F["anomaly_summary.txt"]
    D --> G["notifier.py\n(HTML Builder + SMTP / Dry-Run\n+ Audit Logging)"]
    F --> G
    G --> H["alert_email_preview.html"]
    G --> I["alert_log.csv"]
    G --> J["Manager Inbox (Optional Live SMTP)"]
```

### Pipeline Stages

1. **Data Ingestion & Cleaning (`agent.py`)**
   - Loads `daily_business_metrics.xlsx`, parses `Date` as datetime, and sorts ascending.
   - Reports missing values before cleaning and imputes numeric gaps using linear interpolation with forward-fill fallback so no `NaN` values break downstream calculations.
2. **Baseline Calculation & Anomaly Detection (`agent.py`)**
   - Computes **prior 7-day rolling mean, median, and standard deviation** using `.shift(1).rolling(window=7, min_periods=3)` so each day is compared against *previous* days rather than including itself.
   - Flags anomalies on the latest 2 days using dual thresholds:
     - `|pct_change vs. rolling median| > 25%` **OR** `|Z-score| > 2.0`
   - Classifies each flagged metric by:
     - **Direction:** `SPIKE` or `DROP`
     - **Severity:** `CRITICAL` (`|pct_change| >= 50%` or `|z_score| >= 3.0`) or `WARNING`
     - **Business Impact:** `GOOD`, `BAD`, or `NEUTRAL` (e.g., `Ad_Cost` is treated as `NEUTRAL` in isolation until paired with conversion/revenue context)
   - Exports structured findings by date to `detected_anomalies.json`.
3. **Executive Summarization (`summarizer.py`)**
   - Reads `detected_anomalies.json` and uses a deterministic **offline business-insight engine** (zero API key required) to correlate *combinations* of anomalies and produce a jargon-free brief:
     - **Headline** (one-line overall status)
     - **What Happened** (plain-English bullets + day-over-day trend note)
     - **Root Cause Hypotheses** (cross-metric diagnosis such as paid traffic surge + conversion collapse or refund wave)
     - **Recommended Actions** (prioritized `P1`/`P2`/`P3` next steps)
   - Includes an optional `generate_llm_summary()` stub guarded by `GEMINI_API_KEY` for easy upgrade to a live LLM with automatic offline fallback.
   - Writes the brief to `anomaly_summary.txt`.
4. **HTML Email Alerting & Audit Logging (`notifier.py`)**
   - Renders a responsive, email-safe HTML report (`alert_email_preview.html`) featuring a color-coded status banner, KPI strip, full anomaly table with pill badges, narrative bullets, root cause cards, and `P1`/`P2` action items.
   - Sends live email via `smtplib` with TLS (`starttls()`) when SMTP credentials are configured in `.env` or environment variables; otherwise runs safely in **dry-run mode**.
   - Appends every execution (`run_timestamp`, `date_checked`, `total_anomalies`, `critical_count`, `delivery_status`) to `alert_log.csv`.

---

## 3. Key Engineering Decisions

### Why a 7-Day Rolling Median (Instead of Mean)?
Consecutive anomalies contaminate a rolling mean and inflate the rolling standard deviation, which can mask an ongoing outage by Day 2. In our own synthetic test run:

| Metric | Day 1 (`2026-12-18`) Z-Score | Day 2 (`2026-12-19`) Z-Score | Day 2 Rolling Mean | Day 2 Rolling Median |
| --- | ---: | ---: | ---: | ---: |
| `Revenue` | `-7.77` | `-2.52` | `$28,284.07` *(skewed)* | `$31,367.55` *(stable)* |
| `Refunds` | `+24.79` | `+3.39` | `$1,222.64` *(skewed)* | `$751.74` *(stable)* |

Because the **median** resists extreme outliers, `% Change vs. Median` stayed sharply indicative on Day 2 (`-67.0%` Revenue, `+655.0%` Refunds) even after Day 1 entered the lookback window.

### Why Pair Z-Score with `% Change` Thresholds?
- **Z-score alone** is sensitive to variance collapse (tiny `std` triggers noisy alerts on minor dollar moves) and variance inflation (one prior spike shrinks Day 2's Z-score).
- **`% Change` alone** ignores normal volatility (a `26%` swing might be routine for a noisy metric or alarming for a steady one).
- **Combining both** (`|pct_change| > 25%` **OR** `|z_score| > 2.0`), with a division-by-zero guard when `std == 0`, catches both sharp statistical outliers and sustained business-meaningful shifts.

### Safe-by-Default Design
- **Offline-first:** Runs completely locally with zero API keys or SMTP credentials required.
- **No leaked secrets:** `.env` is ignored via `.gitignore`; `.env.example` holds placeholders only.
- **Zero extra dependencies:** Uses only `pandas` and `openpyxl` on top of the Python standard library (`csv`, `html`, `json`, `smtplib`, `ssl`, `email`).

---

## 4. How to Run Locally

### Prerequisites
- Python 3.10+ (tested on Python 3.14.6)

### Setup & Run (Dry-Run Mode)
```bash
# 1. Install dependencies
pip install pandas openpyxl

# 2. Generate the 30-day sample dataset (includes 2 missing cells + 2 anomaly days)
python generate_data.py

# 3. Run the full end-to-end monitoring pipeline
python agent.py
```

After running `python agent.py`, inspect:
- `detected_anomalies.json` — structured anomaly output
- `anomaly_summary.txt` — plain-English executive brief
- `alert_email_preview.html` — rendered HTML alert email (open in any browser)
- `alert_log.csv` — timestamped audit log (`DRY_RUN_SAVED` when SMTP is unconfigured)

### Optional: Enable Live Gmail SMTP Alerts
1. Copy the template file:
   ```bash
   cp .env.example .env
   ```
   *(On Windows PowerShell: `Copy-Item .env.example .env`)*
2. Generate a **16-character Gmail App Password** in your Google Account security settings (requires 2-Step Verification; do not use your regular Gmail password).
3. Update `.env`:
   ```env
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SENDER_EMAIL=your_email@gmail.com
   SENDER_APP_PASSWORD=your_16_char_app_password
   RECIPIENT_EMAIL=manager@example.com
   GEMINI_API_KEY=
   ```
4. Re-run `python agent.py`. The agent automatically detects `.env`, sends the multipart text+HTML email over TLS, and logs `SENT` in `alert_log.csv`.

---

## 5. Project Structure

```text
ai-anomaly-agent/
├── generate_data.py             # Generates a 30-day synthetic e-commerce Excel dataset with anomalies & missing cells
├── daily_business_metrics.xlsx  # Sample input dataset (30 rows × 7 KPI columns)
├── agent.py                     # Pipeline orchestrator: cleaning, baselines, dual anomaly detection, end-to-end run
├── detected_anomalies.json      # Structured flagged anomalies grouped by date (output of Step 3)
├── summarizer.py                # Offline executive brief engine + optional GEMINI_API_KEY LLM stub
├── anomaly_summary.txt          # Plain-English daily executive brief (output of Step 4)
├── notifier.py                  # HTML email builder, .env loader, SMTP/dry-run sender, and CSV logger
├── alert_email_preview.html     # Always-saved browser preview of the latest HTML alert email
├── alert_log.csv                # Append-only audit log of every alert run and delivery status
├── .env.example                 # Safe placeholder template for SMTP and optional LLM credentials
├── .gitignore                   # Excludes .env, __pycache__/, *.pyc, and .DS_Store from Git
└── README.md                    # Project documentation and setup guide
```

> **Security note:** `.env` is listed in `.gitignore` and is never committed to version control. Always keep real credentials strictly in your local `.env` file or secret manager.

---

## Sample Output Snapshot

From the included 30-day dataset (`2026-12-19` — latest day):

- **Headline:** `CRITICAL ALERT: Revenue dropped 67% despite 62% more traffic, while refunds surged — likely checkout/payment failure or poor ad targeting plus fulfillment issues.`
- **Key Metrics:** Revenue `-67.0%` (`$10,335.90` vs. `$31,367.55` median), Conversion Rate `-76.5%` (`0.72%` vs. `3.06%`), Traffic `+61.9%` (`18,240` vs. `11,268.0`), Ad Cost `+81.9%` (`$5,890.00` vs. `$3,237.62`), Refunds `+655.0%` (`$5,675.25` vs. `$751.74`).
- **Delivery Status:** Saved to `alert_email_preview.html` and logged as `DRY_RUN_SAVED` in `alert_log.csv`.
