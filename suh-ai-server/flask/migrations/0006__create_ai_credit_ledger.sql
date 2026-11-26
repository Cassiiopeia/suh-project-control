-- AI credit ledger (#236): remaining prepaid credit per provider account, entered by hand
-- providers have no balance API, so the owner records what the billing page shows
CREATE TABLE IF NOT EXISTS ai_credit_account (
    id SERIAL PRIMARY KEY,
    -- provider code, source of truth: config/ai_credit_config.py PROVIDERS
    provider VARCHAR(40) NOT NULL,
    display_name VARCHAR(100) NOT NULL UNIQUE,
    billing_page_url VARCHAR(500) NOT NULL DEFAULT '',
    -- ISO 4217, fixed after creation (history rows carry no currency)
    currency_code VARCHAR(3) NOT NULL DEFAULT 'USD',
    -- NULL: balance never recorded
    remaining_amount NUMERIC(14, 2),
    -- NULL: no low balance warning
    low_balance_threshold_amount NUMERIC(14, 2),
    memo VARCHAR(500) NOT NULL DEFAULT '',
    balance_checked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- one row per recorded balance (also when the amount did not change: it marks a check)
CREATE TABLE IF NOT EXISTS ai_credit_balance_history (
    id SERIAL PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES ai_credit_account (id) ON DELETE CASCADE,
    -- NULL: first record
    previous_amount NUMERIC(14, 2),
    remaining_amount NUMERIC(14, 2) NOT NULL,
    memo VARCHAR(200) NOT NULL DEFAULT '',
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ai_credit_balance_history_account_idx
    ON ai_credit_balance_history (account_id, recorded_at DESC);

-- default accounts, same values as config/ai_credit_config.py PROVIDERS (checked by test_ai_credit_service)
INSERT INTO ai_credit_account (provider, display_name, billing_page_url)
VALUES ('google_ai_studio', 'Google AI Studio', 'https://aistudio.google.com/usage?tab=billing'),
       ('openai', 'OpenAI Platform', 'https://platform.openai.com/settings/organization/billing/overview'),
       ('anthropic', 'Claude Console', 'https://platform.claude.com/settings/billing')
ON CONFLICT (display_name) DO NOTHING;
