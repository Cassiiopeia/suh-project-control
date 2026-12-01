-- AI credit auto collection (#237): the server reads balances with a stored browser session
-- external_account_id: provider side organization id, links a ledger account to what the collector reads
ALTER TABLE ai_credit_account ADD COLUMN IF NOT EXISTS external_account_id VARCHAR(100);

CREATE UNIQUE INDEX IF NOT EXISTS ai_credit_account_external_idx
    ON ai_credit_account (provider, external_account_id) WHERE external_account_id IS NOT NULL;

-- one browser session (Playwright storage state JSON) per provider
-- encrypted_storage_state: salt(16) | nonce(12) | AES-256-GCM ciphertext+tag, secret AI_CREDIT_SESSION_SECRET (not in DB)
CREATE TABLE IF NOT EXISTS ai_credit_collector_session (
    provider VARCHAR(40) PRIMARY KEY,
    encrypted_storage_state BYTEA NOT NULL,
    encryption_scheme VARCHAR(40) NOT NULL,
    -- never (not tried yet) / ok / login_required / failed
    status VARCHAR(20) NOT NULL DEFAULT 'never',
    last_error VARCHAR(200) NOT NULL DEFAULT '',
    last_attempted_at TIMESTAMPTZ,
    last_collected_at TIMESTAMPTZ,
    uploaded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
