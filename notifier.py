"""AI Anomaly Agent - Step 5: HTML email alerts, dry-run preview, and alert logging."""

import csv
import html
import json
import os
import smtplib
import ssl
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_ANOMALIES_FILE = BASE_DIR / "detected_anomalies.json"
DEFAULT_SUMMARY_FILE = BASE_DIR / "anomaly_summary.txt"
DEFAULT_PREVIEW_FILE = BASE_DIR / "alert_email_preview.html"
DEFAULT_LOG_FILE = BASE_DIR / "alert_log.csv"
DEFAULT_ENV_FILE = BASE_DIR / ".env"

CURRENCY_METRICS = {"Revenue", "Ad_Cost", "Refunds"}
COUNT_METRICS = {"Orders", "Traffic"}
RATE_METRICS = {"Conversion_Rate"}


def _load_env_file(env_path: Path = DEFAULT_ENV_FILE) -> None:
    """Load simple KEY=VALUE pairs from .env without requiring external packages."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def _format_metric_value(metric: str, value: float, is_baseline: bool = False) -> str:
    if metric in CURRENCY_METRICS:
        return f"${value:,.2f}"
    if metric in RATE_METRICS:
        return f"{value * 100:.2f}%"
    if metric in COUNT_METRICS:
        return f"{value:,.1f}" if is_baseline else f"{value:,.0f}"
    return f"{value:,.2f}"


def _parse_summary_section(summary_text: str, target_date: str) -> dict[str, list[str] | str]:
    """Extract Headline, What Happened, Root Cause Hypotheses, and Actions for target_date."""
    result: dict[str, list[str] | str] = {
        "headline": "",
        "what_happened": [],
        "hypotheses": [],
        "actions": [],
    }

    marker = f"DATE: {target_date}"
    lines = summary_text.splitlines()
    start_idx = None
    for idx, line in enumerate(lines):
        if line.strip() == marker:
            start_idx = idx + 1
            break

    if start_idx is None:
        return result

    section_lines: list[str] = []
    for line in lines[start_idx:]:
        stripped = line.strip()
        if stripped.startswith("DATE: ") or stripped.startswith("===="):
            break
        section_lines.append(line)

    current_block = None
    for line in section_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("----"):
            continue
        if stripped.startswith("Headline:"):
            result["headline"] = stripped.replace("Headline:", "", 1).strip()
            current_block = None
        elif stripped == "What Happened:":
            current_block = "what_happened"
        elif stripped == "Root Cause Hypotheses:":
            current_block = "hypotheses"
        elif stripped == "Recommended Actions:":
            current_block = "actions"
        elif current_block == "what_happened" and stripped.startswith("- "):
            result["what_happened"].append(stripped[2:].strip())  # type: ignore[union-attr]
        elif current_block == "hypotheses":
            # Strip leading numbering like "1. "
            parts = stripped.split(". ", 1)
            text = parts[1] if len(parts) == 2 and parts[0].isdigit() else stripped
            result["hypotheses"].append(text.strip())  # type: ignore[union-attr]
        elif current_block == "actions" and stripped.startswith("* "):
            result["actions"].append(stripped[2:].strip())  # type: ignore[union-attr]

    return result


def build_html_email(
    anomalies_json_path: str | Path = DEFAULT_ANOMALIES_FILE,
    summary_text_path: str | Path = DEFAULT_SUMMARY_FILE,
) -> tuple[str, str, dict]:
    """Build a modern HTML email alert from detected_anomalies.json and anomaly_summary.txt.

    Returns (subject, html_body, metadata_dict).
    """
    payload = json.loads(Path(anomalies_json_path).read_text(encoding="utf-8"))
    summary_text = Path(summary_text_path).read_text(encoding="utf-8")

    anomalies_by_date: dict[str, list[dict]] = payload.get("anomalies_by_date", {})
    source_file = payload.get("source_file", "daily_business_metrics.xlsx")
    dates = sorted(anomalies_by_date.keys())
    latest_date = dates[-1] if dates else datetime.now().strftime("%Y-%m-%d")
    latest_anomalies = anomalies_by_date.get(latest_date, [])

    total_anomalies = len(latest_anomalies)
    critical_count = sum(1 for item in latest_anomalies if item.get("severity") == "CRITICAL")
    bad_count = sum(1 for item in latest_anomalies if item.get("sentiment") == "BAD")

    sections = _parse_summary_section(summary_text, latest_date)
    headline = str(sections["headline"]) or f"{total_anomalies} anomalies detected on {latest_date}."
    what_happened: list[str] = sections["what_happened"]  # type: ignore[assignment]
    hypotheses: list[str] = sections["hypotheses"]  # type: ignore[assignment]
    actions: list[str] = sections["actions"]  # type: ignore[assignment]

    if critical_count > 0 and bad_count > 0:
        banner_bg = "#b91c1c"
        badge_label = "CRITICAL ALERT"
        subject = f"[CRITICAL] AI Anomaly Alert — {latest_date} ({critical_count} Critical Issues)"
    elif total_anomalies > 0:
        banner_bg = "#b45309"
        badge_label = "WARNING ALERT"
        subject = f"[WARNING] AI Anomaly Alert — {latest_date} ({total_anomalies} Flagged)"
    else:
        banner_bg = "#15803d"
        badge_label = "ALL CLEAR"
        subject = f"[OK] Daily E-Commerce Report — {latest_date} (No Anomalies)"

    # Build anomaly table rows
    table_rows_html = []
    for item in latest_anomalies:
        metric = item["metric"]
        actual_str = _format_metric_value(metric, item["actual"], is_baseline=False)
        baseline_str = _format_metric_value(metric, item["baseline_median"], is_baseline=True)
        pct_str = f"{item['pct_change']:+.1f}%"
        z_str = f"{item['z_score']:+.2f}"
        severity = item["severity"]
        direction = item["direction"]
        sentiment = item["sentiment"]

        sev_bg, sev_fg = ("#fee2e2", "#991b1b") if severity == "CRITICAL" else ("#fef3c7", "#92400e")
        if sentiment == "BAD":
            imp_bg, imp_fg = "#fee2e2", "#991b1b"
        elif sentiment == "GOOD":
            imp_bg, imp_fg = "#dcfce7", "#166534"
        else:
            imp_bg, imp_fg = "#e5e7eb", "#374151"

        table_rows_html.append(
            f"""
            <tr>
              <td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;font-weight:600;color:#111827;">{html.escape(metric.replace("_", " "))}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;text-align:right;color:#111827;">{html.escape(actual_str)}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;text-align:right;color:#4b5563;">{html.escape(baseline_str)}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;text-align:right;font-weight:600;color:{imp_fg};">{html.escape(pct_str)}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;text-align:right;color:#4b5563;">{html.escape(z_str)}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;text-align:center;">
                <span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:{sev_bg};color:{sev_fg};">{html.escape(severity)}</span>
              </td>
              <td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;text-align:center;color:#374151;font-size:12px;">{html.escape(direction)}</td>
              <td style="padding:10px 12px;border-bottom:1px solid #e5e7eb;text-align:center;">
                <span style="display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:{imp_bg};color:{imp_fg};">{html.escape(sentiment)}</span>
              </td>
            </tr>"""
        )

    if not table_rows_html:
        table_rows_html.append(
            """
            <tr>
              <td colspan="8" style="padding:16px;text-align:center;color:#4b5563;">
                No anomalies flagged for this date.
              </td>
            </tr>"""
        )

    bullets_html = "\n".join(
        f'<li style="margin:0 0 8px 0;color:#1f2937;line-height:1.5;">{html.escape(b)}</li>'
        for b in what_happened
    ) or '<li style="color:#4b5563;">No narrative bullets available.</li>'

    hypotheses_html = "\n".join(
        f"""
        <div style="background:#f9fafb;border-left:4px solid #6b7280;padding:10px 14px;margin:0 0 10px 0;border-radius:4px;color:#1f2937;line-height:1.5;">
          <strong>{idx}.</strong> {html.escape(h)}
        </div>"""
        for idx, h in enumerate(hypotheses, start=1)
    ) or '<p style="color:#4b5563;">No root cause hypotheses identified.</p>'

    actions_html_items = []
    for action in actions:
        priority = "P2"
        body = action
        for tag in ("P1", "P2", "P3"):
            if action.startswith(f"{tag} — ") or action.startswith(f"{tag} - "):
                priority = tag
                body = action.split(" ", 2)[2]
                break
        p_bg, p_fg = (
            ("#dc2626", "#ffffff") if priority == "P1"
            else ("#d97706", "#ffffff") if priority == "P2"
            else ("#2563eb", "#ffffff")
        )
        actions_html_items.append(
            f"""
            <div style="display:flex;align-items:flex-start;gap:10px;background:#ffffff;border:1px solid #e5e7eb;border-radius:6px;padding:12px 14px;margin:0 0 10px 0;">
              <span style="display:inline-block;padding:2px 8px;border-radius:4px;font-size:11px;font-weight:700;background:{p_bg};color:{p_fg};white-space:nowrap;">{priority}</span>
              <span style="color:#1f2937;line-height:1.45;">{html.escape(body)}</span>
            </div>"""
        )
    actions_html = "\n".join(actions_html_items) or '<p style="color:#4b5563;">No immediate actions required.</p>'

    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(subject)}</title>
</head>
<body style="margin:0;padding:24px;background-color:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#111827;">
  <div style="max-width:740px;margin:0 auto;background:#ffffff;border-radius:10px;overflow:hidden;box-shadow:0 4px 16px rgba(0,0,0,0.08);border:1px solid #e5e7eb;">

    <!-- Banner -->
    <div style="background:{banner_bg};color:#ffffff;padding:24px 28px;">
      <div style="font-size:12px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;opacity:0.9;margin-bottom:6px;">
        AI Anomaly Agent &bull; {html.escape(badge_label)}
      </div>
      <h1 style="margin:0;font-size:22px;font-weight:700;line-height:1.3;">
        Daily Business Metrics Report — {html.escape(latest_date)}
      </h1>
      <p style="margin:10px 0 0 0;font-size:14px;line-height:1.5;opacity:0.95;">
        {html.escape(headline)}
      </p>
    </div>

    <!-- KPI Strip -->
    <div style="display:table;width:100%;border-collapse:collapse;background:#f9fafb;border-bottom:1px solid #e5e7eb;">
      <div style="display:table-cell;width:33.33%;padding:14px 20px;text-align:center;border-right:1px solid #e5e7eb;">
        <div style="font-size:11px;text-transform:uppercase;color:#6b7280;font-weight:600;">Date Checked</div>
        <div style="font-size:18px;font-weight:700;color:#111827;margin-top:4px;">{html.escape(latest_date)}</div>
      </div>
      <div style="display:table-cell;width:33.33%;padding:14px 20px;text-align:center;border-right:1px solid #e5e7eb;">
        <div style="font-size:11px;text-transform:uppercase;color:#6b7280;font-weight:600;">Total Anomalies</div>
        <div style="font-size:18px;font-weight:700;color:#111827;margin-top:4px;">{total_anomalies}</div>
      </div>
      <div style="display:table-cell;width:33.33%;padding:14px 20px;text-align:center;">
        <div style="font-size:11px;text-transform:uppercase;color:#6b7280;font-weight:600;">Critical Flags</div>
        <div style="font-size:18px;font-weight:700;color:{banner_bg};margin-top:4px;">{critical_count}</div>
      </div>
    </div>

    <!-- Body -->
    <div style="padding:24px 28px;">

      <h2 style="margin:0 0 12px 0;font-size:16px;color:#111827;">Anomaly Breakdown ({html.escape(latest_date)})</h2>
      <div style="overflow-x:auto;margin-bottom:24px;">
        <table style="width:100%;border-collapse:collapse;font-size:13px;border:1px solid #e5e7eb;">
          <thead>
            <tr style="background:#f3f4f6;">
              <th style="padding:10px 12px;text-align:left;border-bottom:2px solid #d1d5db;color:#374151;">Metric</th>
              <th style="padding:10px 12px;text-align:right;border-bottom:2px solid #d1d5db;color:#374151;">Actual</th>
              <th style="padding:10px 12px;text-align:right;border-bottom:2px solid #d1d5db;color:#374151;">Baseline</th>
              <th style="padding:10px 12px;text-align:right;border-bottom:2px solid #d1d5db;color:#374151;">% Change</th>
              <th style="padding:10px 12px;text-align:right;border-bottom:2px solid #d1d5db;color:#374151;">Z-Score</th>
              <th style="padding:10px 12px;text-align:center;border-bottom:2px solid #d1d5db;color:#374151;">Severity</th>
              <th style="padding:10px 12px;text-align:center;border-bottom:2px solid #d1d5db;color:#374151;">Direction</th>
              <th style="padding:10px 12px;text-align:center;border-bottom:2px solid #d1d5db;color:#374151;">Impact</th>
            </tr>
          </thead>
          <tbody>
            {"".join(table_rows_html)}
          </tbody>
        </table>
      </div>

      <h2 style="margin:0 0 10px 0;font-size:16px;color:#111827;">What Happened</h2>
      <ul style="margin:0 0 24px 0;padding-left:20px;font-size:14px;">
        {bullets_html}
      </ul>

      <h2 style="margin:0 0 10px 0;font-size:16px;color:#111827;">Root Cause Hypotheses</h2>
      <div style="margin-bottom:24px;font-size:14px;">
        {hypotheses_html}
      </div>

      <h2 style="margin:0 0 10px 0;font-size:16px;color:#111827;">Recommended Actions</h2>
      <div style="font-size:14px;">
        {actions_html}
      </div>

    </div>

    <!-- Footer -->
    <div style="background:#f9fafb;border-top:1px solid #e5e7eb;padding:14px 28px;font-size:12px;color:#6b7280;">
      Source dataset: {html.escape(source_file)} &bull; Generated at {html.escape(generated_at)} &bull; AI Anomaly Agent
    </div>

  </div>
</body>
</html>
"""

    metadata = {
        "date_checked": latest_date,
        "total_anomalies": total_anomalies,
        "critical_count": critical_count,
    }
    return subject, html_body, metadata


def _append_alert_log(log_path: Path, date_checked: str, total_anomalies: int, critical_count: int, status: str) -> None:
    """Append a timestamped delivery record to alert_log.csv."""
    write_header = not log_path.exists() or log_path.stat().st_size == 0
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with log_path.open("a", newline="", encoding="utf-8") as csvfile:
        writer = csv.writer(csvfile)
        if write_header:
            writer.writerow(
                ["run_timestamp", "date_checked", "total_anomalies", "critical_count", "delivery_status"]
            )
        writer.writerow([timestamp, date_checked, total_anomalies, critical_count, status])


def send_alert(
    anomalies_json_path: str | Path = DEFAULT_ANOMALIES_FILE,
    summary_text_path: str | Path = DEFAULT_SUMMARY_FILE,
    preview_html_path: str | Path = DEFAULT_PREVIEW_FILE,
    log_csv_path: str | Path = DEFAULT_LOG_FILE,
) -> str:
    """Render HTML preview, send email if SMTP credentials are set (else dry-run), and log result."""
    _load_env_file()

    subject, html_body, metadata = build_html_email(anomalies_json_path, summary_text_path)
    preview_path = Path(preview_html_path)
    preview_path.write_text(html_body, encoding="utf-8")

    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.getenv("SMTP_PORT", "587").strip() or 587)
    sender_email = os.getenv("SENDER_EMAIL", "").strip()
    sender_password = os.getenv("SENDER_APP_PASSWORD", "").strip()
    recipient_email = os.getenv("RECIPIENT_EMAIL", "").strip()

    if sender_email and sender_password and recipient_email:
        plain_text = Path(summary_text_path).read_text(encoding="utf-8")
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = sender_email
        msg["To"] = recipient_email
        msg.attach(MIMEText(plain_text, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            context = ssl.create_default_context()
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.starttls(context=context)
                server.login(sender_email, sender_password)
                server.sendmail(sender_email, [recipient_email], msg.as_string())
            status = "SENT"
            print(f"[EMAIL ALERT] Sent live alert email to {recipient_email}")
        except Exception as exc:
            status = "FAILED"
            print(f"[EMAIL ALERT] Failed to send live email ({exc}); preview saved to {preview_path}")
    else:
        status = "DRY_RUN_SAVED"
        print(
            "[EMAIL ALERT - DRY RUN] Live email skipped (missing SENDER_EMAIL, "
            f"SENDER_APP_PASSWORD, or RECIPIENT_EMAIL). HTML preview saved to {preview_path}"
        )

    log_path = Path(log_csv_path)
    _append_alert_log(
        log_path=log_path,
        date_checked=metadata["date_checked"],
        total_anomalies=metadata["total_anomalies"],
        critical_count=metadata["critical_count"],
        status=status,
    )
    print(f"[ALERT LOG] Recorded {status} entry for {metadata['date_checked']} in {log_path}")
    return status


if __name__ == "__main__":
    send_alert()
