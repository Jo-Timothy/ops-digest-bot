from typing import Any
from app.schemas import DailyMetrics


def format_hot_lead_alert(lead: dict[str, Any]) -> str:
    company_part = f" ({lead['company']})" if lead.get("company") else ""
    est = float(lead.get("estimated_value_usd", 0.0))
    lines = [
        f"🔥 HOT LEAD ALERT — Score {lead['score']}/100",
        f"Name: {lead['lead_name']}{company_part}",
        f"Email: {lead['contact_email']} | Source: {lead.get('source', 'web_form')}",
        f"Est. Value: ${est:,.2f} | Urgency: {str(lead.get('urgency', 'high')).upper()}",
        "",
        f"Summary: {lead['summary']}",
        f"Next Action: {lead['recommended_action']}",
        "",
        "Draft Reply (copy-paste):",
        f"\"{lead['draft_reply']}\"",
    ]
    return "\n".join(lines)


def format_daily_bi_digest(metrics: DailyMetrics) -> str:
    if metrics.leads_delta_pct is None:
        trend = f"vs {metrics.leads_yesterday} yesterday"
    elif metrics.leads_delta_pct >= 0:
        trend = f"📈 +{metrics.leads_delta_pct:.1f}% vs yesterday ({metrics.leads_yesterday})"
    else:
        trend = f"📉 {metrics.leads_delta_pct:.1f}% vs yesterday ({metrics.leads_yesterday})"

    lines = [
        f"📊 Daily Owner BI Digest — {metrics.digest_date}",
        "",
        "1. Lead & Sales Pipeline",
        f"• Leads Today: {metrics.leads_today} ({trend})",
        f"• Funnel: 🔥 {metrics.hot_today} HOT | 🟡 {metrics.warm_today} WARM | ⚪ {metrics.cold_today} COLD",
        f"• Est. Pipeline Today: ${metrics.pipeline_today_usd:,.2f} (yesterday: ${metrics.pipeline_yesterday_usd:,.2f})",
    ]

    if metrics.top_hot_leads:
        lines.extend(["", "2. Priority Follow-ups (Top HOT Leads)"])
        for idx, item in enumerate(metrics.top_hot_leads, start=1):
            comp = f" @ {item['company']}" if item.get("company") else ""
            lines.append(
                f"{idx}. {item['lead_name']}{comp} — ${float(item['estimated_value_usd']):,.0f} "
                f"(score {item['score']})\n   → {item['recommended_action']}"
            )
    else:
        lines.extend(["", "2. Priority Follow-ups", "• No HOT leads recorded for this date."])

    ops_lines: list[str] = []
    if metrics.invoices_pending_approval is not None:
        ops_lines.append(f"• Supplier Invoices Pending Approval: {metrics.invoices_pending_approval}")
        ops_lines.append(
            f"• Invoices Approved Today: {metrics.invoices_approved_today_count or 0} "
            f"(USD ${float(metrics.invoices_approved_today_total_usd or 0.0):,.2f})"
        )
    if metrics.dlq_failed_events_total is not None:
        dlq_icon = "✅" if metrics.dlq_failed_events_total == 0 else "⚠️"
        ops_lines.append(f"• {dlq_icon} Webhook Dead-Letter Queue Errors: {metrics.dlq_failed_events_total}")

    if ops_lines:
        lines.extend(["", "3. Cross-System Operations Health", *ops_lines])

    return "\n".join(lines)
