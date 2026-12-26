-- which login account's mailbox a session is logged in with (claude_login_account.id, NULL: not chosen yet)
ALTER TABLE ai_credit_collector_session ADD COLUMN IF NOT EXISTS login_account_id INTEGER;
-- the OpenAI session stored so far belongs to the first registered login account
UPDATE ai_credit_collector_session
SET login_account_id = (SELECT min(id) FROM claude_login_account)
WHERE provider = 'openai' AND login_account_id IS NULL;
