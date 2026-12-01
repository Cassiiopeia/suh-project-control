-- AI credit Discord alerts (#248): last alerted condition per key, so a restart does not resend it
-- alert_key: low:{account_id} | stale:{account_id} | collect:{provider}
CREATE TABLE IF NOT EXISTS ai_credit_alert_state (
    alert_key VARCHAR(80) PRIMARY KEY,
    -- low | stale | login_required | failed
    alert_condition VARCHAR(40) NOT NULL,
    notified_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
