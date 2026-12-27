import logging
import os
import time
from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from app.logging_config import get_logger, log_event
from app.schemas import AILeadAssessment, IncomingLead, QualifiedLeadResult

load_dotenv()

logger = get_logger("ops_digest.qualifier")

QUALIFICATION_PROMPT = """You are a B2B revenue operations analyst qualifying incoming client/order inquiries for an AI Automation & Python API Integration consultancy.

Score the lead from 0 to 100 based on:
- Clear business pain point & automation/integration fit (0-35 pts)
- Explicit or implied budget >= $1,000 USD (0-30 pts)
- Urgency / clear timeline (0-20 pts)
- Decision-maker clarity & company context (0-15 pts)

Rules:
1. Spam, cold pitches, or irrelevant messages must get score <= 15, estimated_value_usd = 0, intent_category = "spam", urgency = "low".
2. Estimate realistic project value in USD (e.g., $1,000 - $5,000 for serious B2B workflow/API builds, $0 if spam or unclear).
3. Keep summary to 1 crisp sentence.
4. Keep draft_reply friendly, direct, and 2-3 sentences proposing a 15-minute discovery call when qualified.
"""


def apply_scoring_guardrails(
    assessment: AILeadAssessment,
    *,
    hot_threshold: int | None = None,
    warm_threshold: int | None = None,
) -> QualifiedLeadResult:
    """Enforce deterministic tier assignment and bounds on AI output."""
    hot_cut = (
        hot_threshold
        if hot_threshold is not None
        else int(os.getenv("HOT_LEAD_SCORE_THRESHOLD", "75"))
    )
    warm_cut = (
        warm_threshold
        if warm_threshold is not None
        else int(os.getenv("WARM_LEAD_SCORE_THRESHOLD", "40"))
    )

    intent = (assessment.intent_category or "general").strip().lower()
    score = max(0, min(100, int(assessment.score)))
    est_value = max(0.0, round(float(assessment.estimated_value_usd), 2))

    raw_urgency = (assessment.urgency or "low").strip().lower()
    urgency = raw_urgency if raw_urgency in ("high", "medium", "low") else "low"

    if intent == "spam":
        score = min(score, 15)
        est_value = 0.0
        urgency = "low"
        tier = "cold"
    elif score >= hot_cut:
        tier = "hot"
    elif score >= warm_cut:
        tier = "warm"
    else:
        tier = "cold"

    return QualifiedLeadResult(
        tier=tier,
        score=score,
        estimated_value_usd=est_value,
        urgency=urgency,
        intent_category=intent,
        summary=assessment.summary.strip(),
        recommended_action=assessment.recommended_action.strip(),
        draft_reply=assessment.draft_reply.strip(),
    )


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, genai_errors.APIError):
        return getattr(exc, "code", None) in (429, 500, 502, 503, 504)
    return isinstance(exc, (TimeoutError, ConnectionError))


def qualify_lead_with_gemini(
    lead: IncomingLead,
    *,
    model: str | None = None,
    max_retries: int = 3,
    base_backoff: float = 2.0,
    correlation_id: str | None = None,
) -> QualifiedLeadResult:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY is not configured in .env or environment")

    target_model = model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    client = genai.Client(api_key=api_key)

    lead_context = (
        f"Lead Name: {lead.lead_name}\n"
        f"Company: {lead.company or 'Not provided'}\n"
        f"Email: {lead.contact_email}\n"
        f"Source: {lead.source}\n"
        f"Message:\n{lead.message}"
    )

    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        started = time.perf_counter()
        try:
            response = client.models.generate_content(
                model=target_model,
                contents=[QUALIFICATION_PROMPT, lead_context],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=AILeadAssessment,
                    temperature=0.0,
                ),
            )
            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            parsed = getattr(response, "parsed", None)
            if isinstance(parsed, AILeadAssessment):
                assessment = parsed
            elif response.text:
                assessment = AILeadAssessment.model_validate_json(response.text)
            else:
                raise RuntimeError("Gemini returned empty response")

            qualified = apply_scoring_guardrails(assessment)
            log_event(
                logger,
                logging.INFO,
                "Lead qualified via Gemini",
                correlation_id=correlation_id,
                model=target_model,
                attempt=attempt,
                elapsed_ms=elapsed_ms,
                tier=qualified.tier,
                score=qualified.score,
                estimated_value_usd=qualified.estimated_value_usd,
            )
            return qualified
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries and _is_retryable(exc):
                delay = base_backoff * (2 ** (attempt - 1))
                log_event(
                    logger,
                    logging.WARNING,
                    "Transient Gemini error; retrying lead qualification",
                    correlation_id=correlation_id,
                    attempt=attempt,
                    retry_in_seconds=delay,
                    error=str(exc),
                )
                time.sleep(delay)
                continue
            raise

    assert last_exc is not None
    raise last_exc
