from typing import Any, Literal
from pydantic import BaseModel, EmailStr, Field


class IncomingLead(BaseModel):
    lead_name: str = Field(..., min_length=1, max_length=120)
    company: str = Field(default="", max_length=160)
    contact_email: EmailStr
    source: str = Field(default="web_form", min_length=1, max_length=60)
    message: str = Field(..., min_length=5, max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class AILeadAssessment(BaseModel):
    """Flat structured schema enforced on Gemini Structured Outputs."""

    score: int = Field(..., description="Lead quality score from 0 to 100 based on budget, urgency, and fit")
    estimated_value_usd: float = Field(
        ..., description="Estimated project or order value in USD (0 if spam or completely unclear)"
    )
    urgency: str = Field(..., description="One of: high, medium, low")
    intent_category: str = Field(
        ...,
        description="Short category like ai_automation, api_integration, invoice_pipeline, consulting, support, or spam",
    )
    summary: str = Field(..., description="Concise 1-sentence executive summary of what the lead wants")
    recommended_action: str = Field(
        ..., description="Concrete next step for the business owner (e.g. Book 15-min discovery call today)"
    )
    draft_reply: str = Field(
        ..., description="Short, polite 2-3 sentence reply message ready for the owner to send"
    )


class QualifiedLeadResult(BaseModel):
    tier: Literal["hot", "warm", "cold"]
    score: int = Field(..., ge=0, le=100)
    estimated_value_usd: float = Field(..., ge=0.0)
    urgency: Literal["high", "medium", "low"]
    intent_category: str
    summary: str
    recommended_action: str
    draft_reply: str


class DailyMetrics(BaseModel):
    digest_date: str
    leads_today: int
    leads_yesterday: int
    leads_delta_pct: float | None = None
    hot_today: int
    warm_today: int
    cold_today: int
    pipeline_today_usd: float
    pipeline_yesterday_usd: float
    top_hot_leads: list[dict[str, Any]] = Field(default_factory=list)
    invoices_pending_approval: int | None = None
    invoices_approved_today_count: int | None = None
    invoices_approved_today_total_usd: float | None = None
    dlq_failed_events_total: int | None = None
