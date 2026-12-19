"""AI Anomaly Agent - Step 4: Executive business summarizer (offline + optional LLM stub)."""

import json
import os
from pathlib import Path

DEFAULT_ANOMALIES_FILE = Path(__file__).resolve().parent / "detected_anomalies.json"
DEFAULT_SUMMARY_FILE = Path(__file__).resolve().parent / "anomaly_summary.txt"


def _index_by_metric(anomalies: list[dict]) -> dict[str, dict]:
    """Map metric names to their anomaly records for quick cross-metric checks."""
    return {item["metric"]: item for item in anomalies}


def _fmt_currency(value: float) -> str:
    return f"${value:,.0f}" if value >= 1000 else f"${value:,.2f}"


def _fmt_pct(value: float) -> str:
    return f"{abs(value):.0f}%"


def _build_headline(anomalies: list[dict], by_metric: dict[str, dict]) -> str:
    """Generate a single-line executive headline tailored to the metric combination."""
    if not anomalies:
        return "ALL CLEAR: No significant business anomalies detected."

    has_critical = any(item["severity"] == "CRITICAL" for item in anomalies)
    bad_count = sum(1 for item in anomalies if item["sentiment"] == "BAD")
    prefix = "CRITICAL ALERT" if (has_critical and bad_count > 0) else "WARNING"

    rev = by_metric.get("Revenue")
    traffic = by_metric.get("Traffic")
    conv = by_metric.get("Conversion_Rate")
    refunds = by_metric.get("Refunds")
    ad_cost = by_metric.get("Ad_Cost")

    if rev and rev["direction"] == "DROP" and traffic and traffic["direction"] == "SPIKE":
        if conv and conv["direction"] == "DROP" and refunds and refunds["direction"] == "SPIKE":
            return (
                f"{prefix}: Revenue dropped {_fmt_pct(rev['pct_change'])} despite "
                f"{_fmt_pct(traffic['pct_change'])} more traffic, while refunds surged — "
                f"likely checkout/payment failure or poor ad targeting plus fulfillment issues."
            )
        return (
            f"{prefix}: Revenue dropped {_fmt_pct(rev['pct_change'])} despite "
            f"{_fmt_pct(traffic['pct_change'])} more traffic — likely ad targeting or checkout failure."
        )

    if rev and rev["direction"] == "DROP" and refunds and refunds["direction"] == "SPIKE":
        return (
            f"{prefix}: Revenue dropped {_fmt_pct(rev['pct_change'])} as refunds jumped "
            f"{_fmt_pct(refunds['pct_change'])} — possible billing, product quality, or fulfillment issue."
        )

    if rev and rev["direction"] == "DROP":
        return (
            f"{prefix}: Revenue fell {_fmt_pct(rev['pct_change'])} below a typical day — "
            f"immediate review of funnel and acquisition channels needed."
        )

    if refunds and refunds["direction"] == "SPIKE":
        return (
            f"{prefix}: Refunds surged {_fmt_pct(refunds['pct_change'])} above normal levels — "
            f"investigate recent orders, shipping, and payment disputes."
        )

    if ad_cost and ad_cost["direction"] == "SPIKE" and conv and conv["direction"] == "DROP":
        return (
            f"{prefix}: Ad spend rose {_fmt_pct(ad_cost['pct_change'])} while conversion fell "
            f"{_fmt_pct(conv['pct_change'])} — marketing efficiency has degraded sharply."
        )

    if bad_count == 0:
        return "POSITIVE UPDATE: Unusual movement detected, with all flagged shifts moving favorably."

    top_bad = max(
        (item for item in anomalies if item["sentiment"] == "BAD"),
        key=lambda x: abs(x["pct_change"]),
    )
    label = top_bad["metric"].replace("_", " ")
    verb = "spiked" if top_bad["direction"] == "SPIKE" else "dropped"
    return f"{prefix}: {label} {verb} {_fmt_pct(top_bad['pct_change'])} compared to a typical day."


def _build_what_happened(by_metric: dict[str, dict], prev_by_metric: dict[str, dict] | None) -> list[str]:
    """Translate anomalies into concise, jargon-free bullet points."""
    bullets: list[str] = []

    if "Revenue" in by_metric:
        r = by_metric["Revenue"]
        word = "fell" if r["direction"] == "DROP" else "rose"
        shortfall = r["baseline_median"] - r["actual"]
        extra = f" (about {_fmt_currency(shortfall)} lost in one day)" if shortfall > 0 else ""
        bullets.append(
            f"Sales revenue {word} {_fmt_pct(r['pct_change'])} from a typical "
            f"{_fmt_currency(r['baseline_median'])} to {_fmt_currency(r['actual'])}{extra}."
        )

    if "Orders" in by_metric:
        o = by_metric["Orders"]
        word = "dropped" if o["direction"] == "DROP" else "climbed"
        bullets.append(
            f"Completed orders {word} {_fmt_pct(o['pct_change'])} "
            f"({o['actual']:,.0f} vs. ~{o['baseline_median']:,.0f} normally)."
        )

    if "Conversion_Rate" in by_metric:
        c = by_metric["Conversion_Rate"]
        word = "collapsed" if c["direction"] == "DROP" and abs(c["pct_change"]) >= 50 else (
            "fell" if c["direction"] == "DROP" else "rose"
        )
        bullets.append(
            f"Visitor-to-buyer conversion {word} {_fmt_pct(c['pct_change'])} "
            f"from {c['baseline_median'] * 100:.2f}% to {c['actual'] * 100:.2f}%."
        )

    if "Traffic" in by_metric:
        t = by_metric["Traffic"]
        word = "surged" if t["direction"] == "SPIKE" else "dropped"
        bullets.append(
            f"Website traffic {word} {_fmt_pct(t['pct_change'])} "
            f"({t['actual']:,.0f} visits vs. ~{t['baseline_median']:,.0f} on a typical day)."
        )

    if "Ad_Cost" in by_metric:
        a = by_metric["Ad_Cost"]
        word = "jumped" if a["direction"] == "SPIKE" else "fell"
        bullets.append(
            f"Daily ad spend {word} {_fmt_pct(a['pct_change'])} to {_fmt_currency(a['actual'])} "
            f"(typically {_fmt_currency(a['baseline_median'])})."
        )

    if "Refunds" in by_metric:
        rf = by_metric["Refunds"]
        word = "spiked" if rf["direction"] == "SPIKE" else "dropped"
        bullets.append(
            f"Refunds {word} {_fmt_pct(rf['pct_change'])} to {_fmt_currency(rf['actual'])} "
            f"(typically {_fmt_currency(rf['baseline_median'])})."
        )

    # Note day-over-day worsening when consecutive anomalous days exist
    if prev_by_metric and "Revenue" in by_metric and "Revenue" in prev_by_metric:
        rev_now = by_metric["Revenue"]["actual"]
        rev_prev = prev_by_metric["Revenue"]["actual"]
        if rev_now < rev_prev:
            bullets.append(
                f"Trend note: Conditions worsened vs. the prior day — revenue fell another "
                f"{_fmt_currency(rev_prev - rev_now)}"
                + (
                    f" and refunds rose an additional "
                    f"{_fmt_currency(by_metric['Refunds']['actual'] - prev_by_metric['Refunds']['actual'])}."
                    if "Refunds" in by_metric
                    and "Refunds" in prev_by_metric
                    and by_metric["Refunds"]["actual"] > prev_by_metric["Refunds"]["actual"]
                    else "."
                )
            )

    return bullets


def _build_hypotheses(by_metric: dict[str, dict]) -> list[str]:
    """Connect multiple anomaly signals into likely business root causes."""
    hypotheses: list[str] = []

    traffic = by_metric.get("Traffic")
    ad_cost = by_metric.get("Ad_Cost")
    conv = by_metric.get("Conversion_Rate")
    rev = by_metric.get("Revenue")
    refunds = by_metric.get("Refunds")
    orders = by_metric.get("Orders")

    # Pattern 1: Paid traffic surge + conversion collapse
    if (
        traffic and traffic["direction"] == "SPIKE"
        and ad_cost and ad_cost["direction"] == "SPIKE"
        and conv and conv["direction"] == "DROP"
    ):
        hypotheses.append(
            "Broken checkout/landing page or low-intent ad traffic: Ad spend and site visits "
            "both jumped sharply, yet shoppers stopped buying — pointing either to a technical "
            "blocker during checkout or campaigns driving unqualified clicks."
        )
    elif traffic and traffic["direction"] == "SPIKE" and conv and conv["direction"] == "DROP":
        hypotheses.append(
            "Unqualified traffic or site friction: Visits jumped while conversion dropped sharply, "
            "which often signals bot/spam traffic, a misconfigured promotion, or a checkout bug."
        )

    # Pattern 2: Ad spend inefficiency
    if ad_cost and ad_cost["direction"] == "SPIKE" and rev and rev["direction"] == "DROP":
        hypotheses.append(
            "Wasted marketing spend: Paying significantly more for ads while revenue falls "
            "cuts return on ad spend steeply and accelerates daily losses."
        )

    # Pattern 3: Refunds surge
    if refunds and refunds["direction"] == "SPIKE":
        if rev and rev["actual"] > 0:
            refund_ratio = (refunds["actual"] / rev["actual"]) * 100
            hypotheses.append(
                f"Fulfillment, billing, or product quality issue: Refunds equaled "
                f"{refund_ratio:.0f}% of the day's revenue — far above normal — suggesting "
                f"delayed/wrong shipments, duplicate charges, or a defective product batch."
            )
        else:
            hypotheses.append(
                "Fulfillment, billing, or product quality issue: Refunds spiked sharply above "
                "normal levels, pointing to customer dissatisfaction, shipping problems, or billing errors."
            )

    # Pattern 4: Fallback if orders/revenue dropped without the combinations above
    if not hypotheses and (
        (rev and rev["direction"] == "DROP") or (orders and orders["direction"] == "DROP")
    ):
        hypotheses.append(
            "Sales funnel slowdown: Revenue and/or orders dropped materially without a clear "
            "offset in traffic or refunds — check pricing changes, stockouts, or tracking errors."
        )

    if not hypotheses:
        hypotheses.append(
            "Isolated metric shift: No compounding cross-metric failure detected; verify whether "
            "a planned campaign or reporting change explains the movement."
        )

    return hypotheses


def _build_actions(by_metric: dict[str, dict]) -> list[str]:
    """Return 2-3 prioritized, concrete next steps based on detected signals."""
    actions: list[str] = []

    conv = by_metric.get("Conversion_Rate")
    traffic = by_metric.get("Traffic")
    ad_cost = by_metric.get("Ad_Cost")
    refunds = by_metric.get("Refunds")
    rev = by_metric.get("Revenue")

    if conv and conv["direction"] == "DROP":
        actions.append(
            "P1 — Test the checkout & payment flow immediately: Place a test order across "
            "desktop and mobile, check payment gateway error logs, and confirm promo/cart pages load properly."
        )

    if ad_cost and ad_cost["direction"] == "SPIKE" and (
        (conv and conv["direction"] == "DROP") or (rev and rev["direction"] == "DROP")
    ):
        actions.append(
            "P1 — Pause or cap the highest-spend campaigns: Freeze newly launched or scaled "
            "ad sets until traffic quality and checkout conversion return to normal."
        )
    elif traffic and traffic["direction"] == "SPIKE" and conv and conv["direction"] == "DROP":
        actions.append(
            "P2 — Audit top traffic sources: Check analytics by channel/region to filter out "
            "bot traffic or broken campaign landing links."
        )

    if refunds and refunds["direction"] == "SPIKE":
        actions.append(
            "P2 — Review today's top refund reasons: Inspect support tickets, payment disputes, "
            "and warehouse/shipping alerts to isolate whether refunds stem from billing, defects, or delays."
        )

    if not actions:
        actions.append(
            "P2 — Validate data accuracy: Confirm the tracking pipeline and source reports "
            "did not introduce duplicate or missing entries."
        )
        actions.append(
            "P3 — Monitor next 24 hours: Keep an eye on tomorrow's metrics to see if the shift persists."
        )

    return actions[:3]


def _generate_deterministic_summary(payload: dict) -> str:
    """Build a structured, offline executive brief from detected_anomalies.json."""
    anomalies_by_date: dict[str, list[dict]] = payload.get("anomalies_by_date", {})
    source_file = payload.get("source_file", "daily_business_metrics.xlsx")
    dates = sorted(anomalies_by_date.keys())

    lines: list[str] = [
        "=" * 74,
        "DAILY E-COMMERCE ANOMALY BRIEF (EXECUTIVE SUMMARY)",
        f"Source: {source_file} | Mode: Offline Business-Insight Engine",
        "=" * 74,
    ]

    if not dates or all(len(anomalies_by_date[d]) == 0 for d in dates):
        lines.extend(
            [
                "",
                "Headline:",
                "  ALL CLEAR: No significant business anomalies detected in the latest period.",
                "",
            ]
        )
        return "\n".join(lines)

    prev_by_metric: dict[str, dict] | None = None
    for date_str in dates:
        anomalies = anomalies_by_date[date_str]
        by_metric = _index_by_metric(anomalies)

        headline = _build_headline(anomalies, by_metric)
        what_happened = _build_what_happened(by_metric, prev_by_metric)
        hypotheses = _build_hypotheses(by_metric)
        actions = _build_actions(by_metric)

        lines.extend(
            [
                "",
                f"DATE: {date_str}",
                "-" * 74,
                f"Headline: {headline}",
                "",
                "What Happened:",
            ]
        )
        for bullet in what_happened:
            lines.append(f"  - {bullet}")

        lines.append("")
        lines.append("Root Cause Hypotheses:")
        for idx, hypothesis in enumerate(hypotheses, start=1):
            lines.append(f"  {idx}. {hypothesis}")

        lines.append("")
        lines.append("Recommended Actions:")
        for action in actions:
            lines.append(f"  * {action}")

        prev_by_metric = by_metric

    lines.extend(["", "=" * 74])
    return "\n".join(lines)


def generate_llm_summary(payload: dict) -> str | None:
    """Optional live-LLM summarization stub guarded by GEMINI_API_KEY.

    When GEMINI_API_KEY is set, you can plug in the Google GenAI SDK here to
    generate a natural-language executive brief from ``payload``.
    Returns None when no API key is configured or the live call is not enabled yet.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None

    # Stub: live Gemini API integration can be enabled here without changing callers.
    # Returning None triggers the automatic fallback to the deterministic engine.
    print("GEMINI_API_KEY detected, but live LLM stub is not wired up yet; falling back to offline engine.")
    return None


def generate_business_summary(
    anomalies_json_path: str | Path = DEFAULT_ANOMALIES_FILE,
    output_path: str | Path = DEFAULT_SUMMARY_FILE,
) -> str:
    """Read detected_anomalies.json, build an executive summary, and save it to text."""
    json_path = Path(anomalies_json_path)
    out_path = Path(output_path)

    payload = json.loads(json_path.read_text(encoding="utf-8"))

    # Use live LLM summary when configured; automatically fall back offline.
    summary = generate_llm_summary(payload)
    if not summary:
        summary = _generate_deterministic_summary(payload)

    out_path.write_text(summary + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    text = generate_business_summary()
    print(text)
    print(f"\nSaved business summary to {DEFAULT_SUMMARY_FILE}")
