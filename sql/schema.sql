CREATE TABLE IF NOT EXISTS leads (
    id SERIAL PRIMARY KEY,
    idempotency_key VARCHAR(128) NOT NULL UNIQUE,
    source VARCHAR(60) NOT NULL DEFAULT 'web_form',
    lead_name VARCHAR(120) NOT NULL,
    company VARCHAR(160) NOT NULL DEFAULT '',
    contact_email VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    tier VARCHAR(16) NOT NULL,
    score INT NOT NULL,
    estimated_value_usd NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
    urgency VARCHAR(16) NOT NULL DEFAULT 'low',
    intent_category VARCHAR(80) NOT NULL DEFAULT 'general',
    summary TEXT NOT NULL,
    recommended_action TEXT NOT NULL,
    draft_reply TEXT NOT NULL,
    telegram_alerted BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_leads_created_at
    ON leads (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_leads_tier_created
    ON leads (tier, created_at DESC);

CREATE TABLE IF NOT EXISTS daily_digests (
    id SERIAL PRIMARY KEY,
    digest_date DATE NOT NULL UNIQUE,
    metrics JSONB NOT NULL,
    message_text TEXT NOT NULL,
    sent_to_telegram BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
