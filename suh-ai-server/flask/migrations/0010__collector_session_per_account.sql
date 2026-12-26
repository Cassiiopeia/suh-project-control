-- collector sessions per (provider, login account): one row for each registered Claude login account
-- account_key: claude_login_account.id, 0 = not tied to a registered account (OpenAI, manual upload)
ALTER TABLE ai_credit_collector_session ADD COLUMN IF NOT EXISTS account_key INTEGER NOT NULL DEFAULT 0;
-- NULL: not known yet, FALSE: the account has no prepaid organization (subscription only)
ALTER TABLE ai_credit_collector_session ADD COLUMN IF NOT EXISTS has_prepaid_credit BOOLEAN;
-- the server logs in again by itself at most once a day
ALTER TABLE ai_credit_collector_session ADD COLUMN IF NOT EXISTS last_auto_login_at TIMESTAMPTZ;

ALTER TABLE ai_credit_collector_session DROP CONSTRAINT IF EXISTS ai_credit_collector_session_pkey;
ALTER TABLE ai_credit_collector_session ADD PRIMARY KEY (provider, account_key);

-- the Claude session stored so far was made with the first registered login account
UPDATE ai_credit_collector_session
SET account_key = COALESCE((SELECT min(id) FROM claude_login_account), 0)
WHERE provider = 'anthropic' AND account_key = 0;

-- which login account a collected ledger entry was read with (shown on the card)
ALTER TABLE ai_credit_account ADD COLUMN IF NOT EXISTS login_account_id INTEGER;
UPDATE ai_credit_account
SET login_account_id = (SELECT min(id) FROM claude_login_account)
WHERE provider = 'anthropic' AND external_account_id IS NOT NULL AND login_account_id IS NULL;
