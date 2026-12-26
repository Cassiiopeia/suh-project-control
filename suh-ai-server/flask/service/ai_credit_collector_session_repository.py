"""
ai_credit_collector_session 표 접근 (#237): (제공자, 로그인 계정)별 암호화 세션 저장·조회·삭제, 수집 결과 기록
암호문은 find_session 에서만 읽음 (상태 목록은 암호문을 꺼내지 않음)
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import psycopg2

from service.audit_database_executor import execute_audit_sql

STATUS_COLUMNS = ('provider, account_key, status, last_error, last_attempted_at, last_collected_at, uploaded_at, '
                  'has_prepaid_credit, login_account_id')
# 제공자마다 한 줄인 세션 (OpenAI, 계정 없이 직접 올린 것)
NO_ACCOUNT_KEY = 0
# status: 아직 시도 안 함 / 수집 성공 / 세션 만료(다시 로그인) / 그 외 실패
STATUS_NEVER = 'never'
STATUS_OK = 'ok'
STATUS_LOGIN_REQUIRED = 'login_required'
STATUS_FAILED = 'failed'
LAST_ERROR_MAX_LENGTH = 200
SESSION_KEY_CONDITION = 'provider = %s AND account_key = %s'


@dataclass
class CollectorSessionStatus:
    provider: str
    account_key: int
    status: str
    last_error: str
    last_attempted_at: Optional[datetime]
    last_collected_at: Optional[datetime]
    uploaded_at: datetime
    has_prepaid_credit: Optional[bool]
    # 메일로 로그인할 때 쓰는 계정 (계정별 제공자는 account_key 와 같음)
    login_account_id: Optional[int] = None


@dataclass
class StoredCollectorSession:
    """복호화 전 세션 (메모리 전용)"""
    provider: str
    encrypted_storage_state: bytes
    encryption_scheme: str


def list_session_statuses() -> list:
    rows = execute_audit_sql(
        f'SELECT {STATUS_COLUMNS} FROM ai_credit_collector_session ORDER BY provider, account_key', fetch='all')
    return [CollectorSessionStatus(*row) for row in rows]


def find_session(provider: str, account_key: int):
    row = execute_audit_sql(
        'SELECT provider, encrypted_storage_state, encryption_scheme FROM ai_credit_collector_session '
        f'WHERE {SESSION_KEY_CONDITION}', (provider, account_key), fetch='one')
    return StoredCollectorSession(row[0], bytes(row[1]), row[2]) if row else None


def save_uploaded_session(provider: str, account_key: int, encrypted_storage_state: bytes, encryption_scheme: str):
    """새 세션 저장 (있으면 교체) + 상태 초기화"""
    execute_audit_sql(
        'INSERT INTO ai_credit_collector_session (provider, account_key, encrypted_storage_state, encryption_scheme) '
        'VALUES (%s, %s, %s, %s) ON CONFLICT (provider, account_key) DO UPDATE SET '
        'encrypted_storage_state = EXCLUDED.encrypted_storage_state, '
        'encryption_scheme = EXCLUDED.encryption_scheme, status = %s, last_error = %s, '
        'uploaded_at = now(), updated_at = now()',
        (provider, account_key, psycopg2.Binary(encrypted_storage_state), encryption_scheme, STATUS_NEVER, ''))


def save_refreshed_session(provider: str, account_key: int, encrypted_storage_state: bytes, encryption_scheme: str):
    """수집 뒤 브라우저가 갱신한 쿠키 저장 (상태·올린 시각 유지)"""
    execute_audit_sql(
        'UPDATE ai_credit_collector_session SET encrypted_storage_state = %s, encryption_scheme = %s, '
        f'updated_at = now() WHERE {SESSION_KEY_CONDITION}',
        (psycopg2.Binary(encrypted_storage_state), encryption_scheme, provider, account_key))


def mark_collection_result(provider: str, account_key: int, status: str, last_error: str = '',
                           has_prepaid_credit: Optional[bool] = None):
    """시도 시각 기록, 성공이면 수집 시각도 갱신 (크레딧 유무는 알게 됐을 때만 바꿈)"""
    execute_audit_sql(
        'UPDATE ai_credit_collector_session SET status = %s, last_error = %s, last_attempted_at = now(), '
        'last_collected_at = CASE WHEN %s THEN now() ELSE last_collected_at END, '
        'has_prepaid_credit = COALESCE(%s, has_prepaid_credit), updated_at = now() '
        f'WHERE {SESSION_KEY_CONDITION}',
        (status, last_error[:LAST_ERROR_MAX_LENGTH], status == STATUS_OK, has_prepaid_credit, provider, account_key))


def set_login_account(provider: str, account_key: int, login_account_id: int):
    execute_audit_sql(
        f'UPDATE ai_credit_collector_session SET login_account_id = %s WHERE {SESSION_KEY_CONDITION}',
        (login_account_id, provider, account_key))


def record_run(provider: str, account_key: int, status: str):
    """수집 시도 1건의 결과와 시각 (세션·금액은 남기지 않음)"""
    execute_audit_sql('INSERT INTO ai_credit_collector_run (provider, account_key, status) VALUES (%s, %s, %s)',
                      (provider, account_key, status))


def count_login_losses(provider: str, account_key: int, window_days: int) -> int:
    """최근 기간에 로그인이 풀린 횟수 (연속된 '로그인 필요'는 1번)"""
    row = execute_audit_sql(
        'SELECT count(*) FROM (SELECT status, attempted_at, lag(status) OVER (ORDER BY attempted_at) AS previous '
        f'FROM ai_credit_collector_run WHERE {SESSION_KEY_CONDITION}) AS runs '
        "WHERE status = %s AND previous IS DISTINCT FROM %s AND attempted_at > now() - interval '1 day' * %s",
        (provider, account_key, STATUS_LOGIN_REQUIRED, STATUS_LOGIN_REQUIRED, window_days), fetch='one')
    return row[0]


def claim_auto_login(provider: str, account_key: int) -> bool:
    """하루 안에 스스로 로그인한 적이 없을 때만 True (자리를 먼저 잡아 메일이 겹쳐 가지 않게)"""
    row = execute_audit_sql(
        'UPDATE ai_credit_collector_session SET last_auto_login_at = now() '
        f'WHERE {SESSION_KEY_CONDITION} AND (last_auto_login_at IS NULL '
        "OR last_auto_login_at < now() - interval '1 day') RETURNING provider",
        (provider, account_key), fetch='one')
    return row is not None


def delete_session(provider: str, account_key: int) -> bool:
    row = execute_audit_sql(
        f'DELETE FROM ai_credit_collector_session WHERE {SESSION_KEY_CONDITION} RETURNING provider',
        (provider, account_key), fetch='one')
    return row is not None
