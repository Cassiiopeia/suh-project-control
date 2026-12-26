"""
ai_credit_account / ai_credit_balance_history 표 접근 (#236): 항목 목록·단건·추가·수정·삭제, 잔액 기록, 이력
자동 수집 연결 (#237): 제공자 쪽 조직 id(external_account_id)로 찾기·연결, 확인 시각만 갱신
DB 는 관제소 DB(AUDIT_DATABASE_URL), 미설정·다운이면 AuditDatabaseUnavailableError
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

import psycopg2

from service.audit_database_executor import execute_audit_sql

ACCOUNT_COLUMNS = ('id, provider, display_name, billing_page_url, currency_code, remaining_amount, '
                   'low_balance_threshold_amount, memo, balance_checked_at, created_at, updated_at, '
                   'external_account_id, login_account_id')
BALANCE_RECORD_COLUMNS = 'id, account_id, previous_amount, remaining_amount, memo, recorded_at'
# 수정 허용 컬럼 (SQL 조립 시 이 목록 밖 키는 무시, 통화는 추가할 때만 정함)
UPDATABLE_ACCOUNT_COLUMNS = ('provider', 'display_name', 'billing_page_url',
                             'low_balance_threshold_amount', 'memo')


class DuplicateAiCreditAccountError(Exception):
    """같은 표시 이름 이미 등록"""


@dataclass
class AiCreditAccount:
    id: int
    provider: str
    display_name: str
    billing_page_url: str
    currency_code: str
    remaining_amount: Optional[Decimal]
    low_balance_threshold_amount: Optional[Decimal]
    memo: str
    balance_checked_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    # 제공자 쪽 조직 id (None: 직접 기록하는 항목)
    external_account_id: Optional[str] = None
    # 자동 수집에 쓴 로그인 계정 (claude_login_account.id, None: 계정과 무관)
    login_account_id: Optional[int] = None


@dataclass
class AiCreditBalanceRecord:
    id: int
    account_id: int
    previous_amount: Optional[Decimal]
    remaining_amount: Decimal
    memo: str
    recorded_at: datetime


def list_accounts() -> list:
    rows = execute_audit_sql(f'SELECT {ACCOUNT_COLUMNS} FROM ai_credit_account ORDER BY id', fetch='all')
    return [AiCreditAccount(*row) for row in rows]


def find_account(account_id: int):
    row = execute_audit_sql(f'SELECT {ACCOUNT_COLUMNS} FROM ai_credit_account WHERE id = %s',
                            (account_id,), fetch='one')
    return AiCreditAccount(*row) if row else None


def insert_account(provider, display_name, billing_page_url, currency_code,
                   low_balance_threshold_amount, memo, external_account_id=None) -> int:
    try:
        row = execute_audit_sql(
            'INSERT INTO ai_credit_account (provider, display_name, billing_page_url, currency_code, '
            'low_balance_threshold_amount, memo, external_account_id) '
            'VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id',
            (provider, display_name, billing_page_url, currency_code, low_balance_threshold_amount, memo,
             external_account_id), fetch='one')
    except psycopg2.errors.UniqueViolation as error:
        raise DuplicateAiCreditAccountError(f'duplicate display name: {display_name}') from error
    return row[0]


def update_account(account_id: int, fields: dict) -> bool:
    """허용 컬럼만 수정 + updated_at 갱신 > 대상 존재 여부"""
    columns = [name for name in UPDATABLE_ACCOUNT_COLUMNS if name in fields]
    if not columns:
        return find_account(account_id) is not None
    assignments = ', '.join(f'{name} = %s' for name in columns)
    try:
        row = execute_audit_sql(
            f'UPDATE ai_credit_account SET {assignments}, updated_at = now() WHERE id = %s RETURNING id',
            (*(fields[name] for name in columns), account_id), fetch='one')
    except psycopg2.errors.UniqueViolation as error:
        raise DuplicateAiCreditAccountError(f"duplicate display name: {fields.get('display_name')}") from error
    return row is not None


def delete_account(account_id: int) -> bool:
    """항목 삭제 (이력은 ON DELETE CASCADE 로 함께 삭제)"""
    row = execute_audit_sql('DELETE FROM ai_credit_account WHERE id = %s RETURNING id', (account_id,), fetch='one')
    return row is not None


def record_balance(account_id: int, remaining_amount: Decimal, memo: str):
    """잔액·확인 시각 갱신 + 이력 1건 추가를 SQL 1건으로 > 추가된 이력 (항목 없으면 None)"""
    # previous: 같은 스냅샷이라 UPDATE 전 값
    row = execute_audit_sql(
        'WITH previous AS (SELECT remaining_amount FROM ai_credit_account WHERE id = %s), '
        'updated AS (UPDATE ai_credit_account SET remaining_amount = %s, balance_checked_at = now(), '
        'updated_at = now() WHERE id = %s RETURNING id) '
        'INSERT INTO ai_credit_balance_history (account_id, previous_amount, remaining_amount, memo) '
        'SELECT updated.id, previous.remaining_amount, %s, %s FROM updated CROSS JOIN previous '
        f'RETURNING {BALANCE_RECORD_COLUMNS}',
        (account_id, remaining_amount, account_id, remaining_amount, memo), fetch='one')
    return AiCreditBalanceRecord(*row) if row else None


def list_balance_history(account_id: int, limit: int) -> list:
    """최근 기록부터"""
    rows = execute_audit_sql(
        f'SELECT {BALANCE_RECORD_COLUMNS} FROM ai_credit_balance_history WHERE account_id = %s '
        'ORDER BY recorded_at DESC, id DESC LIMIT %s', (account_id, limit), fetch='all')
    return [AiCreditBalanceRecord(*row) for row in rows]


# ---------- 자동 수집 연결 (#237) ----------
def find_account_by_external_id(provider: str, external_account_id: str):
    row = execute_audit_sql(
        f'SELECT {ACCOUNT_COLUMNS} FROM ai_credit_account WHERE provider = %s AND external_account_id = %s',
        (provider, external_account_id), fetch='one')
    return AiCreditAccount(*row) if row else None


def list_unlinked_accounts(provider: str) -> list:
    """아직 제공자 쪽 조직과 연결되지 않은 항목 (직접 기록하던 항목)"""
    rows = execute_audit_sql(
        f'SELECT {ACCOUNT_COLUMNS} FROM ai_credit_account WHERE provider = %s AND external_account_id IS NULL '
        'ORDER BY id', (provider,), fetch='all')
    return [AiCreditAccount(*row) for row in rows]


def link_external_account(account_id: int, external_account_id: str):
    execute_audit_sql('UPDATE ai_credit_account SET external_account_id = %s, updated_at = now() WHERE id = %s',
                      (external_account_id, account_id))


def set_login_account(account_id: int, login_account_id: int):
    execute_audit_sql('UPDATE ai_credit_account SET login_account_id = %s WHERE id = %s',
                      (login_account_id, account_id))


def touch_balance_checked(account_id: int):
    """금액 변동 없이 확인만 한 경우: 확인 시각만 갱신 (이력 추가 없음)"""
    execute_audit_sql('UPDATE ai_credit_account SET balance_checked_at = now(), updated_at = now() WHERE id = %s',
                      (account_id,))
