from datetime import date, datetime, timedelta, timezone
from typing import Any
from psycopg.rows import dict_row
from app import db
from app.schemas import DailyMetrics


def compute_delta_pct(today_val: int | float, yesterday_val: int | float) -> float | None:
    if yesterday_val == 0:
        return None
    return round(((today_val - yesterday_val) / yesterday_val) * 100.0, 1)


def compute_daily_metrics(target_date: date | None = None) -> DailyMetrics:
    """Run SQL aggregations across leads (plus invoices & DLQ when present in Supabase)."""
    day = target_date or datetime.now(timezone.utc).date()
    yesterday = day - timedelta(days=1)

    with db.get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            # 1. Lead funnel & pipeline for target day
            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_count,
                    COUNT(*) FILTER (WHERE tier = 'hot') AS hot_count,
                    COUNT(*) FILTER (WHERE tier = 'warm') AS warm_count,
                    COUNT(*) FILTER (WHERE tier = 'cold') AS cold_count,
                    COALESCE(SUM(estimated_value_usd), 0) AS pipeline_usd
                FROM leads
                WHERE (created_at AT TIME ZONE 'UTC')::date = %s;
                """,
                (day,),
            )
            today_row = cur.fetchone() or {}

            # 2. Yesterday comparison
            cur.execute(
                """
                SELECT
                    COUNT(*) AS total_count,
                    COALESCE(SUM(estimated_value_usd), 0) AS pipeline_usd
                FROM leads
                WHERE (created_at AT TIME ZONE 'UTC')::date = %s;
                """,
                (yesterday,),
            )
            yest_row = cur.fetchone() or {}

            # 3. Top 3 HOT leads for target day
            cur.execute(
                """
                SELECT id, lead_name, company, score, estimated_value_usd, summary, recommended_action
                FROM leads
                WHERE (created_at AT TIME ZONE 'UTC')::date = %s
                  AND tier = 'hot'
                ORDER BY score DESC, estimated_value_usd DESC
                LIMIT 3;
                """,
                (day,),
            )
            hot_rows = []
            for r in cur.fetchall():
                item = dict(r)
                item["estimated_value_usd"] = float(item["estimated_value_usd"])
                hot_rows.append(item)

            # 4. Cross-system ops metrics: invoices (from Portfolio #1 if table exists)
            invoices_pending: int | None = None
            invoices_approved_today: int | None = None
            invoices_approved_usd: float | None = None
            if db.table_exists("invoices"):
                cur.execute("SELECT COUNT(*) AS cnt FROM invoices WHERE status = 'pending_approval';")
                invoices_pending = int((cur.fetchone() or {}).get("cnt", 0))

                cur.execute(
                    """
                    SELECT
                        COUNT(*) AS cnt,
                        COALESCE(SUM(CASE WHEN UPPER(currency) = 'USD' THEN total ELSE 0 END), 0) AS total_usd
                    FROM invoices
                    WHERE status = 'approved'
                      AND (reviewed_at AT TIME ZONE 'UTC')::date = %s;
                    """,
                    (day,),
                )
                inv_today = cur.fetchone() or {}
                invoices_approved_today = int(inv_today.get("cnt", 0))
                invoices_approved_usd = float(inv_today.get("total_usd", 0.0))

            # 5. Cross-system ops metrics: dead_letter_queue (from Week 1 if table exists)
            dlq_total: int | None = None
            if db.table_exists("dead_letter_queue"):
                cur.execute("SELECT COUNT(*) AS cnt FROM dead_letter_queue;")
                dlq_total = int((cur.fetchone() or {}).get("cnt", 0))

    leads_today = int(today_row.get("total_count", 0))
    leads_yesterday = int(yest_row.get("total_count", 0))

    return DailyMetrics(
        digest_date=day.isoformat(),
        leads_today=leads_today,
        leads_yesterday=leads_yesterday,
        leads_delta_pct=compute_delta_pct(leads_today, leads_yesterday),
        hot_today=int(today_row.get("hot_count", 0)),
        warm_today=int(today_row.get("warm_count", 0)),
        cold_today=int(today_row.get("cold_count", 0)),
        pipeline_today_usd=float(today_row.get("pipeline_usd", 0.0)),
        pipeline_yesterday_usd=float(yest_row.get("pipeline_usd", 0.0)),
        top_hot_leads=hot_rows,
        invoices_pending_approval=invoices_pending,
        invoices_approved_today_count=invoices_approved_today,
        invoices_approved_today_total_usd=invoices_approved_usd,
        dlq_failed_events_total=dlq_total,
    )
