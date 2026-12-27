# Ops Digest & AI Lead Qualifier (`ops-digest-bot`)

A hybrid **n8n + Python FastAPI** operational automation microservice that qualifies incoming B2B leads/orders in real time with **Gemini Structured Outputs**, fires instant **Telegram HOT Lead Alerts**, and delivers an automated **Daily Owner BI Digest** powered by **PostgreSQL (Supabase)** SQL aggregations.

---

## Business Problem

Small-to-midsize business owners lose deals and operational visibility in two predictable ways:

1. **Slow lead response & inbox noise** — high-value B2B inquiries sit buried behind low-intent messages and spam for hours.
2. **Fragmented operational data** — owners have to check 3–4 dashboards (CRM, invoicing, webhook error logs) just to know how the business performed today.

**`ops-digest-bot`** pairs **n8n** (visual triggers, cron schedules, and SaaS connectors) with a **tested Python FastAPI microservice** (AI scoring guardrails, SQL analytics, API-key authentication, and anti-spam controls).

---

## Hybrid Architecture (n8n + Python FastAPI)

```mermaid
flowchart LR
    subgraph Flow1["Flow 1: Real-time Lead Qualification"]
        Form["Web Form / CRM Webhook"] --> N8N1["n8n Webhook Trigger"]
        N8N1 -->|"POST /leads/qualify (X-API-Key)"| API1["FastAPI + Gemini Structured Output<br/>(app/qualifier.py)"]
        API1 -->|"Score 0-100 + HOT/WARM/COLD"| DB[("Supabase PostgreSQL:<br/>leads & daily_digests")]
        API1 -->|"tier == hot"| TG1["Telegram Instant HOT Lead Alert<br/>+ Copy-Paste Draft Reply"]
    end

    subgraph Flow2["Flow 2: Daily Owner BI Digest (08:00 WIB)"]
        Cron["n8n Schedule Trigger (Daily)"] -->|"POST /digest/daily (X-API-Key)"| API2["FastAPI SQL Analytics Engine<br/>(app/analytics.py)"]
        API2 -->|"Cross-Table SQL: leads + invoices + DLQ"| DB
        API2 -->|"Executive Summary"| TG2["Telegram Daily Owner BI Digest"]
    end
```

---

## Core Capabilities

- **Internal API Key Security (`app/auth.py`)**: Protects operational endpoints (`/leads/qualify`, `/leads`, `/digest/daily`) with `X-API-Key` verified via `hmac.compare_digest` (`401 Unauthorized` on missing/invalid key).
- **AI Lead Qualification + Deterministic Guardrails (`app/qualifier.py`)**: Uses `google-genai` (`gemini-3.5-flash-lite`) with Pydantic v2 `response_schema`, enforces deterministic tier boundaries (`hot >= 75`, `warm >= 40`, `cold < 40`), clamps spam to `cold` (`score <= 15`, `$0`), and generates a copy-paste follow-up reply.
- **Idempotent Lead Ingestion (`app/db.py`)**: Deduplicates repeated form submissions via `UNIQUE(idempotency_key)` before invoking Gemini (`200 duplicate`), saving AI quota and keeping funnel counts accurate.
- **Cross-System SQL BI Digest (`app/analytics.py`, `app/digest.py`)**:
  - Aggregates leads today vs yesterday (`%` change), funnel counts (`HOT` / `WARM` / `COLD`), estimated pipeline USD, and Top 3 HOT follow-ups.
  - Automatically detects and includes **cross-system operational health** when sibling tables exist in the same PostgreSQL instance: pending/approved supplier invoices (`invoices`) and webhook failures (`dead_letter_queue`).
  - Built-in same-day anti-spam protection (`UNIQUE(digest_date)` unless `force=true`).
- **Import-Ready n8n Workflows & Docker Stack**: Includes two ready-to-import n8n workflow JSON files under `n8n/workflows/` plus `Dockerfile` and `docker-compose.yml` for 1-command local or VPS deployment.

---

## Example Live Telegram Output

```text
📊 Daily Owner BI Digest — 2026-12-27

1. Lead & Sales Pipeline
• Leads Today: 4 (📈 +33.3% vs yesterday (3))
• Funnel: 🔥 2 HOT | 🟡 1 WARM | ⚪ 1 COLD
• Est. Pipeline Today: $10,300.00 (yesterday: $3,200.00)

2. Priority Follow-ups (Top HOT Leads)
1. Elena Rodriguez @ GlobalFresh Imports — $6,500 (score 95)
   → Book 15-minute discovery call today to discuss the invoice automation and Stripe integration scope.
2. Marcus Chen @ Pacific Cold Chain — $2,500 (score 94)
   → Reply within 1 hour with 15-min discovery call link and 25-invoice benchmark report.

3. Cross-System Operations Health
• Supplier Invoices Pending Approval: 0
• Invoices Approved Today: 3 (USD $199.28)
• ✅ Webhook Dead-Letter Queue Errors: 0
```

---

## Project Structure

```text
ops-digest-bot/
├── app/
│   ├── main.py             # FastAPI endpoints (/health, /leads/qualify, /leads, /digest/daily)
│   ├── schemas.py          # Pydantic v2 models (IncomingLead, AILeadAssessment, DailyMetrics)
│   ├── auth.py             # X-API-Key verification with hmac.compare_digest
│   ├── qualifier.py        # Gemini Structured Output + deterministic tier/spam guardrails
│   ├── analytics.py        # PostgreSQL SQL aggregations (day-over-day + cross-system ops)
│   ├── digest.py           # HOT Lead alert & Daily Owner BI Digest formatters
│   ├── db.py               # Supabase/PostgreSQL persistence & idempotency
│   ├── telegram_notify.py  # Telegram Bot API delivery helper
│   └── logging_config.py   # Structured JSON logger with automatic secret redaction
├── n8n/
│   └── workflows/
│       ├── lead_qualifier_workflow.json      # Importable n8n webhook -> FastAPI -> IF HOT flow
│       └── daily_owner_digest_workflow.json  # Importable n8n daily 08:00 schedule -> BI digest flow
├── scripts/
│   └── seed_demo_data.py   # Populates 2-day synthetic lead dataset for live demos
├── sql/
│   └── schema.sql          # PostgreSQL DDL for leads & daily_digests
├── tests/
│   └── test_ops_digest.py  # Isolated pytest suite (7 test cases)
├── Dockerfile
├── docker-compose.yml      # Runs ops-digest-api + self-hosted n8n together
├── pyproject.toml
├── requirements.txt
├── .env.example
└── README.md
```

---

## Quick Start (Local Python)

### 1. Install dependencies & configure `.env`

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
```

Fill in `DATABASE_URL`, `GEMINI_API_KEY`, `GEMINI_MODEL` (`gemini-3.5-flash-lite`), `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and a random `INTERNAL_API_KEY`.

### 2. Initialize PostgreSQL schema & (optional) seed demo leads

```bash
python -m app.db
python -m scripts.seed_demo_data
```

### 3. Run API server & automated tests

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
pytest -v
```

---

## Hybrid Deployment with Self-Hosted n8n (Docker / VPS)

```bash
docker compose up -d --build
```

1. Open n8n at `http://127.0.0.1:5678` (or expose via Cloudflare Tunnel on a Linux VPS).
2. Go to **Workflows → Import from File** and import:
   - [n8n/workflows/lead_qualifier_workflow.json](n8n/workflows/lead_qualifier_workflow.json)
   - [n8n/workflows/daily_owner_digest_workflow.json](n8n/workflows/daily_owner_digest_workflow.json)
3. Activate both workflows — n8n authenticates to `http://ops-digest-api:8000` automatically using `$env.INTERNAL_API_KEY`.
