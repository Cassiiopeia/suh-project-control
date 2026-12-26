-- one row per collection attempt: when and how it ended (no session or amount), used to see how often a login is lost
CREATE TABLE IF NOT EXISTS ai_credit_collector_run (
    id BIGSERIAL PRIMARY KEY,
    provider VARCHAR(40) NOT NULL,
    account_key INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(20) NOT NULL,
    attempted_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ai_credit_collector_run_provider_time
    ON ai_credit_collector_run (provider, account_key, attempted_at);
