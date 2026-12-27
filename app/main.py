import logging
import uuid
from datetime import date, datetime, timezone
from typing import Literal
from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse
from app import analytics, db, digest, telegram_notify
from app.auth import verify_internal_api_key
from app.logging_config import get_logger, log_event
from app.qualifier import qualify_lead_with_gemini
from app.schemas import IncomingLead

logger = get_logger("ops_digest.api")

app = FastAPI(title="Ops Digest & Lead Qualifier API", version="1.0.0")


@app.get("/health")
def health_check():
    try:
        db_ok = db.check_db_connection()
    except Exception as exc:
        log_event(logger, logging.ERROR, "Health check DB failure", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        )
    if not db_ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection failed",
        )
    return {"status": "ok", "database": "connected"}


@app.post("/leads/qualify", dependencies=[Depends(verify_internal_api_key)])
def qualify_lead(
    payload: IncomingLead,
    x_correlation_id: str | None = Header(default=None, alias="X-Correlation-ID"),
):
    correlation_id = (x_correlation_id or str(uuid.uuid4())).strip()
    headers = {"X-Correlation-ID": correlation_id}
    idem_key = db.derive_lead_idempotency_key(payload)

    # 1. Check duplicate BEFORE calling Gemini API
    existing = db.find_lead_by_idempotency_key(idem_key)
    if existing:
        log_event(
            logger,
            logging.INFO,
            "Duplicate lead skipped",
            correlation_id=correlation_id,
            lead_id=existing["id"],
            idempotency_key=idem_key,
        )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            headers=headers,
            content={
                "status": "duplicate",
                "lead_id": existing["id"],
                "lead": existing,
                "correlation_id": correlation_id,
            },
        )

    # 2. AI qualification + deterministic scoring guardrails
    try:
        qualified = qualify_lead_with_gemini(payload, correlation_id=correlation_id)
    except Exception as exc:
        log_event(
            logger,
            logging.ERROR,
            "Lead qualification failed",
            correlation_id=correlation_id,
            error=str(exc),
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"AI qualification failed: {exc}",
        )

    # 3. Persist idempotently
    lead_id, is_duplicate = db.insert_qualified_lead(
        idempotency_key=idem_key,
        lead=payload,
        qualified=qualified,
    )
    saved = db.get_lead_by_id(lead_id)
    if is_duplicate:
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            headers=headers,
            content={
                "status": "duplicate",
                "lead_id": lead_id,
                "lead": saved,
                "correlation_id": correlation_id,
            },
        )

    # 4. Instant Telegram alert ONLY for HOT leads
    telegram_alerted = False
    if saved and qualified.tier == "hot":
        try:
            msg_id = telegram_notify.send_telegram_message(
                digest.format_hot_lead_alert(saved),
                correlation_id=correlation_id,
            )
            if msg_id is not None:
                db.mark_lead_telegram_alerted(lead_id)
                saved["telegram_alerted"] = True
                telegram_alerted = True
        except Exception as exc:
            log_event(
                logger,
                logging.WARNING,
                "Failed to send Telegram HOT lead alert",
                correlation_id=correlation_id,
                lead_id=lead_id,
                error=str(exc),
            )

    log_event(
        logger,
        logging.INFO,
        "Lead qualified and stored",
        correlation_id=correlation_id,
        lead_id=lead_id,
        tier=qualified.tier,
        score=qualified.score,
        telegram_alerted=telegram_alerted,
    )
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        headers=headers,
        content={
            "status": "qualified",
            "lead_id": lead_id,
            "tier": qualified.tier,
            "score": qualified.score,
            "telegram_alerted": telegram_alerted,
            "lead": saved,
            "correlation_id": correlation_id,
        },
    )


@app.get("/leads", dependencies=[Depends(verify_internal_api_key)])
def get_leads(
    tier: Literal["hot", "warm", "cold"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    rows = db.list_leads(tier=tier, limit=limit)
    return {"count": len(rows), "leads": rows}


@app.post("/digest/daily", dependencies=[Depends(verify_internal_api_key)])
def trigger_daily_digest(
    digest_date: date | None = Query(default=None, description="Target UTC date (YYYY-MM-DD); defaults to today"),
    force: bool = Query(default=False, description="Set true to regenerate and resend for an existing date"),
    x_correlation_id: str | None = Header(default=None, alias="X-Correlation-ID"),
):
    correlation_id = (x_correlation_id or str(uuid.uuid4())).strip()
    headers = {"X-Correlation-ID": correlation_id}
    target_day = digest_date or datetime.now(timezone.utc).date()

    # Anti-spam: do not resend twice on the same date unless force=true
    if not force:
        existing = db.get_daily_digest_by_date(target_day)
        if existing:
            log_event(
                logger,
                logging.INFO,
                "Daily digest already sent for date",
                correlation_id=correlation_id,
                digest_date=target_day.isoformat(),
                digest_id=existing["id"],
            )
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                headers=headers,
                content={
                    "status": "already_sent",
                    "digest_id": existing["id"],
                    "digest_date": existing["digest_date"],
                    "metrics": existing["metrics"],
                    "message_text": existing["message_text"],
                    "correlation_id": correlation_id,
                },
            )

    metrics = analytics.compute_daily_metrics(target_day)
    message_text = digest.format_daily_bi_digest(metrics)

    sent_ok = False
    try:
        msg_id = telegram_notify.send_telegram_message(message_text, correlation_id=correlation_id)
        sent_ok = msg_id is not None
    except Exception as exc:
        log_event(
            logger,
            logging.WARNING,
            "Failed to deliver daily digest to Telegram",
            correlation_id=correlation_id,
            digest_date=target_day.isoformat(),
            error=str(exc),
        )

    digest_id, _ = db.save_daily_digest(
        digest_date=target_day,
        metrics=metrics,
        message_text=message_text,
        sent_to_telegram=sent_ok,
        force=force,
    )

    log_event(
        logger,
        logging.INFO,
        "Daily owner BI digest generated",
        correlation_id=correlation_id,
        digest_id=digest_id,
        digest_date=target_day.isoformat(),
        leads_today=metrics.leads_today,
        hot_today=metrics.hot_today,
        sent_to_telegram=sent_ok,
    )
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        headers=headers,
        content={
            "status": "sent" if sent_ok else "generated",
            "digest_id": digest_id,
            "digest_date": target_day.isoformat(),
            "sent_to_telegram": sent_ok,
            "metrics": metrics.model_dump(mode="json"),
            "message_text": message_text,
            "correlation_id": correlation_id,
        },
    )
