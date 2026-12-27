"""Seed realistic synthetic leads for yesterday & today so the Daily Owner BI Digest shows live trends.

Usage:
    python -m scripts.seed_demo_data
"""

from datetime import datetime, timedelta, timezone
from app import db
from app.schemas import IncomingLead, QualifiedLeadResult


def seed_demo_leads() -> list[int]:
    db.init_schema()
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)

    samples = [
        # Yesterday leads (3 leads, total est. pipeline $3,200)
        (
            "demo-seed-yest-1",
            yesterday,
            IncomingLead(
                lead_name="Rina Wijaya",
                company="PT Distribusi Cepat",
                contact_email="rina@distribusicepat.example",
                source="web_form",
                message="Need automated supplier invoice extraction from WhatsApp/PDF into PostgreSQL, budget $2,000.",
            ),
            QualifiedLeadResult(
                tier="hot",
                score=86,
                estimated_value_usd=2000.0,
                urgency="high",
                intent_category="invoice_pipeline",
                summary="Logistics distributor seeking a $2k automated PDF invoice parser into PostgreSQL.",
                recommended_action="Send Loom demo of invoice-parser-ai and book a 15-min scope call.",
                draft_reply="Hi Rina, thanks for reaching out! We build production PDF-to-PostgreSQL invoice pipelines with human approval gates. Would you be free for a quick 15-minute call tomorrow to review your sample invoices?",
            ),
        ),
        (
            "demo-seed-yest-2",
            yesterday,
            IncomingLead(
                lead_name="Daniel Tan",
                company="Apex Retail Group",
                contact_email="daniel@apexretail.example",
                source="linkedin",
                message="Exploring syncing Shopify orders to our internal ERP via webhook bridge next month.",
            ),
            QualifiedLeadResult(
                tier="warm",
                score=62,
                estimated_value_usd=1200.0,
                urgency="medium",
                intent_category="api_integration",
                summary="Retail group exploring a Shopify-to-ERP webhook sync bridge for next month.",
                recommended_action="Share webhook-relay-api reliability overview and follow up next week.",
                draft_reply="Hi Daniel, we specialize in idempotent webhook bridges with automatic retries and dead-letter queues. Happy to share a 2-minute overview and align before your rollout next month.",
            ),
        ),
        (
            "demo-seed-yest-3",
            yesterday,
            IncomingLead(
                lead_name="Promo Bot",
                company="CheapBacklinks",
                contact_email="promo@cheapbacklinks.example",
                source="web_form",
                message="Buy 5000 guaranteed SEO backlinks today for $19!",
            ),
            QualifiedLeadResult(
                tier="cold",
                score=5,
                estimated_value_usd=0.0,
                urgency="low",
                intent_category="spam",
                summary="Unsolicited SEO backlink spam submission.",
                recommended_action="Ignore and archive.",
                draft_reply="No reply needed.",
            ),
        ),
        # Today leads (3 baseline leads before live Gemini test lead!)
        (
            "demo-seed-today-1",
            now,
            IncomingLead(
                lead_name="Marcus Chen",
                company="Pacific Cold Chain",
                contact_email="mchen@pacificcoldchain.example",
                source="referral",
                message="We process 400 supplier invoices/week manually and need an AI parser with Telegram approval asap. Budget $2,500 + monthly retainer.",
            ),
            QualifiedLeadResult(
                tier="hot",
                score=94,
                estimated_value_usd=2500.0,
                urgency="high",
                intent_category="invoice_pipeline",
                summary="Cold-chain distributor processing 400 invoices/week with $2,500 budget and retainer interest.",
                recommended_action="Reply within 1 hour with 15-min discovery call link and 25-invoice benchmark report.",
                draft_reply="Hi Marcus, cutting manual entry on 400 weekly invoices is exactly what our AI parser with Telegram approval was built for. Let's jump on a 15-minute call today so I can walk you through our live benchmark.",
            ),
        ),
        (
            "demo-seed-today-2",
            now,
            IncomingLead(
                lead_name="Sarah Alatas",
                company="Klinik Sehat Prima",
                contact_email="sarah@kliniksehat.example",
                source="web_form",
                message="Interested in daily automated revenue summary sent to owners on Telegram from our Postgres DB.",
            ),
            QualifiedLeadResult(
                tier="warm",
                score=68,
                estimated_value_usd=1300.0,
                urgency="medium",
                intent_category="bi_digest",
                summary="Medical clinic interested in daily automated PostgreSQL revenue digests via Telegram.",
                recommended_action="Send sample Daily Owner BI Digest screenshot and ask about current DB schema.",
                draft_reply="Hi Sarah, we build automated PostgreSQL-to-Telegram executive digests tailored for clinic owners. Could you share which booking or POS database you currently use?",
            ),
        ),
        (
            "demo-seed-today-3",
            now,
            IncomingLead(
                lead_name="Alex Student",
                company="",
                contact_email="alex.study@example.com",
                source="web_form",
                message="Can you help me debug my college Python homework for free?",
            ),
            QualifiedLeadResult(
                tier="cold",
                score=12,
                estimated_value_usd=0.0,
                urgency="low",
                intent_category="support",
                summary="Unpaid student homework request outside commercial B2B scope.",
                recommended_action="Politely decline or send public learning resources.",
                draft_reply="Hi Alex, we focus on B2B automation projects, so we can't take on homework help—wishing you the best with your course!",
            ),
        ),
    ]

    inserted_ids: list[int] = []
    for key, ts, lead, qual in samples:
        lead_id, is_dup = db.insert_qualified_lead(
            idempotency_key=key,
            lead=lead,
            qualified=qual,
            created_at=ts,
        )
        if not is_dup:
            inserted_ids.append(lead_id)

    print(f"Seeded {len(inserted_ids)} new demo leads (IDs: {inserted_ids}).")
    return inserted_ids


if __name__ == "__main__":
    seed_demo_leads()
