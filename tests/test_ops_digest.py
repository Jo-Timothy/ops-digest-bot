import json
import logging
from datetime import date, datetime, timezone
from typing import Any
import pytest
from fastapi.testclient import TestClient
from app import analytics, db, digest, main, telegram_notify
from app.logging_config import JsonFormatter
from app.qualifier import apply_scoring_guardrails
from app.schemas import AILeadAssessment, DailyMetrics, IncomingLead, QualifiedLeadResult

TEST_API_KEY = "test-internal-n8n-api-key-2026"


class InMemoryOpsDB:
    def __init__(self) -> None:
        self.leads: dict[int, dict[str, Any]] = {}
        self.digests: dict[str, dict[str, Any]] = {}
        self._lead_seq = 0
        self._digest_seq = 0

    def check_db_connection(self) -> bool:
        return True

    def find_lead_by_idempotency_key(self, idempotency_key: str) -> dict[str, Any] | None:
        for lead in self.leads.values():
            if lead["idempotency_key"] == idempotency_key:
                return dict(lead)
        return None

    def insert_qualified_lead(
        self,
        *,
        idempotency_key: str,
        lead: IncomingLead,
        qualified: QualifiedLeadResult,
        created_at: datetime | None = None,
    ) -> tuple[int, bool]:
        existing = self.find_lead_by_idempotency_key(idempotency_key)
        if existing:
            return int(existing["id"]), True

        self._lead_seq += 1
        lid = self._lead_seq
        self.leads[lid] = {
            "id": lid,
            "idempotency_key": idempotency_key,
            "source": lead.source,
            "lead_name": lead.lead_name,
            "company": lead.company,
            "contact_email": str(lead.contact_email).lower(),
            "message": lead.message,
            "tier": qualified.tier,
            "score": qualified.score,
            "estimated_value_usd": qualified.estimated_value_usd,
            "urgency": qualified.urgency,
            "intent_category": qualified.intent_category,
            "summary": qualified.summary,
            "recommended_action": qualified.recommended_action,
            "draft_reply": qualified.draft_reply,
            "telegram_alerted": False,
            "created_at": (created_at or datetime.now(timezone.utc)).isoformat(),
        }
        return lid, False

    def get_lead_by_id(self, lead_id: int) -> dict[str, Any] | None:
        item = self.leads.get(lead_id)
        return dict(item) if item else None

    def mark_lead_telegram_alerted(self, lead_id: int) -> None:
        if lead_id in self.leads:
            self.leads[lead_id]["telegram_alerted"] = True

    def list_leads(self, tier: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        rows = list(self.leads.values())
        if tier:
            rows = [r for r in rows if r["tier"] == tier]
        return rows[:limit]

    def get_daily_digest_by_date(self, digest_date: date) -> dict[str, Any] | None:
        item = self.digests.get(digest_date.isoformat())
        return dict(item) if item else None

    def save_daily_digest(
        self,
        *,
        digest_date: date,
        metrics: DailyMetrics,
        message_text: str,
        sent_to_telegram: bool,
        force: bool = False,
    ) -> tuple[int, bool]:
        key = digest_date.isoformat()
        if key in self.digests and not force:
            return int(self.digests[key]["id"]), True
        if key not in self.digests:
            self._digest_seq += 1
            did = self._digest_seq
        else:
            did = int(self.digests[key]["id"])
        self.digests[key] = {
            "id": did,
            "digest_date": key,
            "metrics": metrics.model_dump(mode="json"),
            "message_text": message_text,
            "sent_to_telegram": sent_to_telegram,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return did, False


@pytest.fixture()
def fake_db(monkeypatch: pytest.MonkeyPatch) -> InMemoryOpsDB:
    store = InMemoryOpsDB()
    monkeypatch.setenv("INTERNAL_API_KEY", TEST_API_KEY)
    monkeypatch.setattr(db, "check_db_connection", store.check_db_connection)
    monkeypatch.setattr(db, "find_lead_by_idempotency_key", store.find_lead_by_idempotency_key)
    monkeypatch.setattr(db, "insert_qualified_lead", store.insert_qualified_lead)
    monkeypatch.setattr(db, "get_lead_by_id", store.get_lead_by_id)
    monkeypatch.setattr(db, "mark_lead_telegram_alerted", store.mark_lead_telegram_alerted)
    monkeypatch.setattr(db, "list_leads", store.list_leads)
    monkeypatch.setattr(db, "get_daily_digest_by_date", store.get_daily_digest_by_date)
    monkeypatch.setattr(db, "save_daily_digest", store.save_daily_digest)
    return store


@pytest.fixture()
def client(fake_db: InMemoryOpsDB) -> TestClient:
    return TestClient(main.app)


def _auth_headers() -> dict[str, str]:
    return {"X-API-Key": TEST_API_KEY}


# 1. Missing or wrong X-API-Key -> 401
def test_protected_endpoints_reject_missing_or_wrong_api_key(client: TestClient) -> None:
    payload = {
        "lead_name": "Test User",
        "contact_email": "test@example.com",
        "message": "Need Python API automation help this week.",
    }
    assert client.post("/leads/qualify", json=payload).status_code == 401
    assert client.post("/leads/qualify", json=payload, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.post("/digest/daily").status_code == 401
    assert client.get("/leads").status_code == 401


# 2. Deterministic scoring guardrails clamp score, tier, and spam
def test_scoring_guardrails_assign_tiers_and_clamp_spam() -> None:
    hot = apply_scoring_guardrails(
        AILeadAssessment(
            score=92,
            estimated_value_usd=2500,
            urgency="HIGH",
            intent_category="invoice_pipeline",
            summary="Urgent invoice pipeline build.",
            recommended_action="Call today.",
            draft_reply="Let's talk today.",
        ),
        hot_threshold=75,
        warm_threshold=40,
    )
    assert hot.tier == "hot"
    assert hot.urgency == "high"

    warm = apply_scoring_guardrails(
        AILeadAssessment(
            score=55,
            estimated_value_usd=1000,
            urgency="medium",
            intent_category="consulting",
            summary="Exploring automation options.",
            recommended_action="Send case studies.",
            draft_reply="Here are two examples.",
        ),
        hot_threshold=75,
        warm_threshold=40,
    )
    assert warm.tier == "warm"

    spam = apply_scoring_guardrails(
        AILeadAssessment(
            score=88,  # Even if AI hallucinated a high score on spam, guardrail clamps it!
            estimated_value_usd=9999,
            urgency="high",
            intent_category="spam",
            summary="SEO spam.",
            recommended_action="Ignore.",
            draft_reply="None.",
        )
    )
    assert spam.tier == "cold"
    assert spam.score <= 15
    assert spam.estimated_value_usd == 0.0


# 3. HOT lead triggers instant Telegram alert; COLD lead does not
def test_hot_lead_alerts_telegram_while_cold_lead_does_not(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tg_messages: list[str] = []

    def mock_send_tg(text: str, **_kw: Any) -> int:
        tg_messages.append(text)
        return 501

    monkeypatch.setattr(telegram_notify, "send_telegram_message", mock_send_tg)

    # HOT lead
    monkeypatch.setattr(
        main,
        "qualify_lead_with_gemini",
        lambda _lead, **_kw: QualifiedLeadResult(
            tier="hot",
            score=91,
            estimated_value_usd=2500.0,
            urgency="high",
            intent_category="invoice_pipeline",
            summary="Needs AI invoice automation asap.",
            recommended_action="Book discovery call today.",
            draft_reply="Hi! Let's schedule a 15-min call.",
        ),
    )
    r_hot = client.post(
        "/leads/qualify",
        headers=_auth_headers(),
        json={
            "lead_name": "Marcus",
            "company": "Pacific Freight",
            "contact_email": "marcus@pacific.example",
            "message": "Need AI invoice parser urgently, budget $2,500.",
            "idempotency_key": "lead-hot-1",
        },
    )
    assert r_hot.status_code == 201
    assert r_hot.json()["tier"] == "hot"
    assert r_hot.json()["telegram_alerted"] is True
    assert len(tg_messages) == 1
    assert "HOT LEAD ALERT" in tg_messages[0]

    # COLD lead
    monkeypatch.setattr(
        main,
        "qualify_lead_with_gemini",
        lambda _lead, **_kw: QualifiedLeadResult(
            tier="cold",
            score=10,
            estimated_value_usd=0.0,
            urgency="low",
            intent_category="spam",
            summary="Spam.",
            recommended_action="Ignore.",
            draft_reply="None.",
        ),
    )
    r_cold = client.post(
        "/leads/qualify",
        headers=_auth_headers(),
        json={
            "lead_name": "Spammer",
            "contact_email": "spam@example.com",
            "message": "Buy cheap links now!",
            "idempotency_key": "lead-cold-1",
        },
    )
    assert r_cold.status_code == 201
    assert r_cold.json()["tier"] == "cold"
    assert r_cold.json()["telegram_alerted"] is False
    assert len(tg_messages) == 1  # Still 1; cold lead did not spam Telegram


# 4. Duplicate lead idempotency_key returns 200 without calling Gemini again
def test_duplicate_lead_skips_gemini_call(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ai_calls = 0

    def mock_qualify(_lead: IncomingLead, **_kw: Any) -> QualifiedLeadResult:
        nonlocal ai_calls
        ai_calls += 1
        return QualifiedLeadResult(
            tier="warm",
            score=60,
            estimated_value_usd=1200.0,
            urgency="medium",
            intent_category="api_integration",
            summary="Webhook bridge inquiry.",
            recommended_action="Send overview.",
            draft_reply="Happy to help.",
        )

    monkeypatch.setattr(main, "qualify_lead_with_gemini", mock_qualify)
    monkeypatch.setattr(telegram_notify, "send_telegram_message", lambda _txt, **_kw: None)

    payload = {
        "lead_name": "Daniel",
        "contact_email": "daniel@example.com",
        "message": "Interested in webhook sync between Shopify and Postgres.",
        "idempotency_key": "dup-lead-001",
    }
    r1 = client.post("/leads/qualify", headers=_auth_headers(), json=payload)
    r2 = client.post("/leads/qualify", headers=_auth_headers(), json=payload)

    assert r1.status_code == 201
    assert r2.status_code == 200
    assert r2.json()["status"] == "duplicate"
    assert ai_calls == 1


# 5. Daily BI Digest sends once and prevents same-day spam unless force=true
def test_daily_digest_anti_spam_and_force_resend(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent_texts: list[str] = []

    sample_metrics = DailyMetrics(
        digest_date="2026-12-27",
        leads_today=4,
        leads_yesterday=2,
        leads_delta_pct=100.0,
        hot_today=2,
        warm_today=1,
        cold_today=1,
        pipeline_today_usd=4500.0,
        pipeline_yesterday_usd=2000.0,
        top_hot_leads=[
            {
                "id": 1,
                "lead_name": "Marcus",
                "company": "Pacific Cold Chain",
                "score": 94,
                "estimated_value_usd": 2500.0,
                "summary": "400 invoices/week",
                "recommended_action": "Book call today",
            }
        ],
        invoices_pending_approval=2,
        invoices_approved_today_count=1,
        invoices_approved_today_total_usd=165.0,
        dlq_failed_events_total=0,
    )

    monkeypatch.setattr(analytics, "compute_daily_metrics", lambda _day: sample_metrics)
    monkeypatch.setattr(
        telegram_notify,
        "send_telegram_message",
        lambda text, **_kw: (sent_texts.append(text) or 888),
    )

    r1 = client.post("/digest/daily?digest_date=2026-12-27", headers=_auth_headers())
    assert r1.status_code == 201
    assert r1.json()["sent_to_telegram"] is True
    assert "Daily Owner BI Digest" in r1.json()["message_text"]
    assert "Supplier Invoices Pending Approval: 2" in r1.json()["message_text"]
    assert len(sent_texts) == 1

    # Second call on same date -> anti-spam 200 already_sent
    r2 = client.post("/digest/daily?digest_date=2026-12-27", headers=_auth_headers())
    assert r2.status_code == 200
    assert r2.json()["status"] == "already_sent"
    assert len(sent_texts) == 1

    # Explicit force=true -> regenerates and resends
    r3 = client.post("/digest/daily?digest_date=2026-12-27&force=true", headers=_auth_headers())
    assert r3.status_code == 201
    assert len(sent_texts) == 2


# 6. Structured JSON log redacts API keys & tokens
def test_json_logger_redacts_secrets() -> None:
    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="ops_digest.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Redaction check",
        args=(),
        exc_info=None,
    )
    record.extra_fields = {
        "correlation_id": "corr-55",
        "x_api_key": "super-secret-n8n-key",
        "telegram_bot_token": "999:SECRET",
        "tier": "hot",
    }
    raw = formatter.format(record)
    parsed = json.loads(raw)
    assert parsed["x_api_key"] == "[REDACTED]"
    assert parsed["telegram_bot_token"] == "[REDACTED]"
    assert parsed["tier"] == "hot"
    assert "super-secret-n8n-key" not in raw


# 7. Health endpoint works without API key
def test_health_endpoint_returns_200(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "database": "connected"}
