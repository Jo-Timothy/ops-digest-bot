import hashlib
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from app.schemas import DailyMetrics, IncomingLead, QualifiedLeadResult

load_dotenv()

SCHEMA_SQL_PATH = Path(__file__).resolve().parent.parent / "sql" / "schema.sql"


def get_connection() -> psycopg.Connection:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL is not configured in .env or environment")
    return psycopg.connect(database_url, prepare_threshold=None)


def check_db_connection() -> bool:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
            return cur.fetchone() == (1,)


def init_schema() -> None:
    ddl = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(ddl)


def derive_lead_idempotency_key(lead: IncomingLead) -> str:
    if lead.idempotency_key and lead.idempotency_key.strip():
        return lead.idempotency_key.strip()
    fingerprint = f"{lead.contact_email.lower()}|{lead.source.lower()}|{lead.message.strip().lower()}"
    digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:32]
    return f"lead:{digest}"


def _serialize_lead(row: dict[str, Any]) -> dict[str, Any]:
    data = dict(row)
    if data.get("estimated_value_usd") is not None:
        data["estimated_value_usd"] = float(data["estimated_value_usd"])
    if data.get("created_at") is not None and hasattr(data["created_at"], "isoformat"):
        data["created_at"] = data["created_at"].isoformat()
    return data


def find_lead_by_idempotency_key(idempotency_key: str) -> dict[str, Any] | None:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM leads WHERE idempotency_key = %s;", (idempotency_key,))
            row = cur.fetchone()
            return _serialize_lead(row) if row else None


def insert_qualified_lead(
    *,
    idempotency_key: str,
    lead: IncomingLead,
    qualified: QualifiedLeadResult,
    created_at: datetime | None = None,
) -> tuple[int, bool]:
    """Insert a qualified lead idempotently. Returns (lead_id, is_duplicate)."""
    if created_at is not None:
        sql = """
            INSERT INTO leads (
                idempotency_key, source, lead_name, company, contact_email, message,
                tier, score, estimated_value_usd, urgency, intent_category,
                summary, recommended_action, draft_reply, created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (idempotency_key) DO NOTHING
            RETURNING id;
        """
        params: tuple[Any, ...] = (
            idempotency_key,
            lead.source.strip(),
            lead.lead_name.strip(),
            lead.company.strip(),
            str(lead.contact_email).lower(),
            lead.message.strip(),
            qualified.tier,
            qualified.score,
            qualified.estimated_value_usd,
            qualified.urgency,
            qualified.intent_category.strip()[:80],
            qualified.summary.strip(),
            qualified.recommended_action.strip(),
            qualified.draft_reply.strip(),
            created_at,
        )
    else:
        sql = """
            INSERT INTO leads (
                idempotency_key, source, lead_name, company, contact_email, message,
                tier, score, estimated_value_usd, urgency, intent_category,
                summary, recommended_action, draft_reply
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (idempotency_key) DO NOTHING
            RETURNING id;
        """
        params = (
            idempotency_key,
            lead.source.strip(),
            lead.lead_name.strip(),
            lead.company.strip(),
            str(lead.contact_email).lower(),
            lead.message.strip(),
            qualified.tier,
            qualified.score,
            qualified.estimated_value_usd,
            qualified.urgency,
            qualified.intent_category.strip()[:80],
            qualified.summary.strip(),
            qualified.recommended_action.strip(),
            qualified.draft_reply.strip(),
        )

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            if not row:
                cur.execute("SELECT id FROM leads WHERE idempotency_key = %s;", (idempotency_key,))
                existing = cur.fetchone()
                return int(existing[0]), True
            return int(row[0]), False


def get_lead_by_id(lead_id: int) -> dict[str, Any] | None:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM leads WHERE id = %s;", (lead_id,))
            row = cur.fetchone()
            return _serialize_lead(row) if row else None


def mark_lead_telegram_alerted(lead_id: int) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE leads SET telegram_alerted = TRUE WHERE id = %s;", (lead_id,))


def list_leads(tier: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if tier:
                cur.execute(
                    "SELECT * FROM leads WHERE tier = %s ORDER BY created_at DESC LIMIT %s;",
                    (tier, limit),
                )
            else:
                cur.execute("SELECT * FROM leads ORDER BY created_at DESC LIMIT %s;", (limit,))
            return [_serialize_lead(r) for r in cur.fetchall()]


def get_daily_digest_by_date(digest_date: date) -> dict[str, Any] | None:
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM daily_digests WHERE digest_date = %s;", (digest_date,))
            row = cur.fetchone()
            if not row:
                return None
            data = dict(row)
            data["digest_date"] = data["digest_date"].isoformat()
            if hasattr(data.get("created_at"), "isoformat"):
                data["created_at"] = data["created_at"].isoformat()
            return data


def save_daily_digest(
    *,
    digest_date: date,
    metrics: DailyMetrics,
    message_text: str,
    sent_to_telegram: bool,
    force: bool = False,
) -> tuple[int, bool]:
    """Persist daily digest. Returns (digest_id, already_existed)."""
    if force:
        sql = """
            INSERT INTO daily_digests (digest_date, metrics, message_text, sent_to_telegram)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (digest_date) DO UPDATE
            SET metrics = EXCLUDED.metrics,
                message_text = EXCLUDED.message_text,
                sent_to_telegram = EXCLUDED.sent_to_telegram,
                created_at = NOW()
            RETURNING id;
        """
    else:
        sql = """
            INSERT INTO daily_digests (digest_date, metrics, message_text, sent_to_telegram)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (digest_date) DO NOTHING
            RETURNING id;
        """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (digest_date, Jsonb(metrics.model_dump(mode="json")), message_text, sent_to_telegram),
            )
            row = cur.fetchone()
            if not row:
                cur.execute("SELECT id FROM daily_digests WHERE digest_date = %s;", (digest_date,))
                existing = cur.fetchone()
                return int(existing[0]), True
            return int(row[0]), False


def table_exists(table_name: str) -> bool:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass(%s) IS NOT NULL;", (f"public.{table_name}",))
            row = cur.fetchone()
            return bool(row and row[0])


if __name__ == "__main__":
    init_schema()
    ok = check_db_connection()
    print("Schema ops-digest-bot diterapkan & koneksi DB berhasil!" if ok else "Koneksi DB gagal.")
