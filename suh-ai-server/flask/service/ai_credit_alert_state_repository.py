"""
ai_credit_alert_state 표 접근 (#248): 알림 키별로 마지막에 알린 조건
"""
from service.audit_database_executor import execute_audit_sql


def list_states() -> dict:
    """알림 키 > 알린 조건"""
    return dict(execute_audit_sql('SELECT alert_key, alert_condition FROM ai_credit_alert_state', fetch='all'))


def save_state(alert_key: str, alert_condition: str):
    execute_audit_sql(
        'INSERT INTO ai_credit_alert_state (alert_key, alert_condition) VALUES (%s, %s) '
        'ON CONFLICT (alert_key) DO UPDATE SET alert_condition = EXCLUDED.alert_condition, notified_at = now()',
        (alert_key, alert_condition))


def delete_state(alert_key: str):
    execute_audit_sql('DELETE FROM ai_credit_alert_state WHERE alert_key = %s', (alert_key,))
