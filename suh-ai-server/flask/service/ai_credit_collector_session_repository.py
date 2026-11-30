"""
ai_credit_collector_session 표 접근 (#237): 제공자별 암호화 세션 저장·조회·삭제, 수집 결과 기록
암호문은 find_session 에서만 읽음 (상태 목록은 암호문을 꺼내지 않음)
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import psycopg2

from service.audit_database_executor import execute_audit_sql

STATUS_COLUMNS = 'provider, status, last_error, last_attempted_at, last_collected_at, uploaded_at'
# status: 아직 시도 안 함 / 수집 성공 / 세션 만료(다시 올려야 함) / 그 외 실패
STATUS_NEVER = 'never'
STATUS_OK = 'ok'
STATUS_LOGIN_REQUIRED = 'login_required'
STATUS_FAILED = 'failed'
LAST_ERROR_MAX_LENGTH = 200


@dataclass
class CollectorSessionStatus:
    provider: str
    status: str
    last_error: str
    last_attempted_at: Optional[datetime]
    last_collected_at: Optional[datetime]
    uploaded_at: datetime


@dataclass
class StoredCollectorSession:
    """복호화 전 세션 (메모리 전용)"""
    provider: str
    encrypted_storage_state: bytes
    encryption_scheme: str


def list_session_statuses() -> list:
    rows = execute_audit_sql(f'SELECT {STATUS_COLUMNS} FROM ai_credit_collector_session ORDER BY provider',
                             fetch='all')
    return [CollectorSessionStatus(*row) for row in rows]


def find_session(provider: str):
    row = execute_audit_sql(
        'SELECT provider, encrypted_storage_state, encryption_scheme FROM ai_credit_collector_session '
        'WHERE provider = %s', (provider,), fetch='one')
    return StoredCollectorSession(row[0], bytes(row[1]), row[2]) if row else None


def save_uploaded_session(provider: str, encrypted_storage_state: bytes, encryption_scheme: str):
    """새 세션 저장 (있으면 교체) + 상태 초기화"""
    execute_audit_sql(
        'INSERT INTO ai_credit_collector_session (provider, encrypted_storage_state, encryption_scheme) '
        'VALUES (%s, %s, %s) ON CONFLICT (provider) DO UPDATE SET '
        'encrypted_storage_state = EXCLUDED.encrypted_storage_state, '
        'encryption_scheme = EXCLUDED.encryption_scheme, status = %s, last_error = %s, '
        'uploaded_at = now(), updated_at = now()',
        (provider, psycopg2.Binary(encrypted_storage_state), encryption_scheme, STATUS_NEVER, ''))


def save_refreshed_session(provider: str, encrypted_storage_state: bytes, encryption_scheme: str):
    """수집 뒤 브라우저가 갱신한 쿠키 저장 (상태·올린 시각 유지)"""
    execute_audit_sql(
        'UPDATE ai_credit_collector_session SET encrypted_storage_state = %s, encryption_scheme = %s, '
        'updated_at = now() WHERE provider = %s',
        (psycopg2.Binary(encrypted_storage_state), encryption_scheme, provider))


def mark_collection_result(provider: str, status: str, last_error: str = ''):
    """시도 시각 기록, 성공이면 수집 시각도 갱신"""
    execute_audit_sql(
        'UPDATE ai_credit_collector_session SET status = %s, last_error = %s, last_attempted_at = now(), '
        'last_collected_at = CASE WHEN %s THEN now() ELSE last_collected_at END, updated_at = now() '
        'WHERE provider = %s',
        (status, last_error[:LAST_ERROR_MAX_LENGTH], status == STATUS_OK, provider))


def delete_session(provider: str) -> bool:
    row = execute_audit_sql('DELETE FROM ai_credit_collector_session WHERE provider = %s RETURNING provider',
                            (provider,), fetch='one')
    return row is not None
