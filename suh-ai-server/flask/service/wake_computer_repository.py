"""
wake_computer 표 접근: 목록·단건·추가·수정·삭제, 켜기 결과 기록
DB 는 관제소 DB(AUDIT_DATABASE_URL), 미설정·다운이면 AuditDatabaseUnavailableError
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import psycopg2

from service.audit_database_executor import execute_audit_sql

COMPUTER_COLUMNS = ('id, name, mac_address, host, wake_port, check_port, last_woken_at, last_wake_result, '
                    'created_at, updated_at')
EDITABLE_COLUMNS = ('name', 'mac_address', 'host', 'wake_port', 'check_port')


class DuplicateWakeComputerError(Exception):
    """같은 이름 이미 등록"""


@dataclass
class WakeComputer:
    id: int
    name: str
    mac_address: str
    host: str
    wake_port: int
    check_port: Optional[int]
    last_woken_at: Optional[datetime]
    last_wake_result: Optional[str]
    created_at: datetime
    updated_at: datetime


def list_computers() -> list:
    """등록 순 (첫 컴퓨터가 맨 위)"""
    rows = execute_audit_sql(f'SELECT {COMPUTER_COLUMNS} FROM wake_computer ORDER BY id', fetch='all')
    return [WakeComputer(*row) for row in rows]


def find_computer(computer_id: int):
    row = execute_audit_sql(f'SELECT {COMPUTER_COLUMNS} FROM wake_computer WHERE id = %s', (computer_id,), fetch='one')
    return WakeComputer(*row) if row else None


def insert_computer(values: dict) -> int:
    try:
        row = execute_audit_sql(
            f"INSERT INTO wake_computer ({', '.join(EDITABLE_COLUMNS)}) VALUES (%s, %s, %s, %s, %s) RETURNING id",
            tuple(values[column] for column in EDITABLE_COLUMNS), fetch='one')
    except psycopg2.errors.UniqueViolation as error:
        raise DuplicateWakeComputerError(values['name']) from error
    return row[0]


def update_computer(computer_id: int, values: dict) -> bool:
    """전체 항목 교체 > 대상 존재 여부"""
    assignments = ', '.join(f'{column} = %s' for column in EDITABLE_COLUMNS)
    try:
        row = execute_audit_sql(
            f'UPDATE wake_computer SET {assignments}, updated_at = now() WHERE id = %s RETURNING id',
            (*(values[column] for column in EDITABLE_COLUMNS), computer_id), fetch='one')
    except psycopg2.errors.UniqueViolation as error:
        raise DuplicateWakeComputerError(values['name']) from error
    return row is not None


def delete_computer(computer_id: int) -> bool:
    row = execute_audit_sql('DELETE FROM wake_computer WHERE id = %s RETURNING id', (computer_id,), fetch='one')
    return row is not None


def record_wake(computer_id: int, result: str):
    """켜기 시도 시각과 결과"""
    execute_audit_sql('UPDATE wake_computer SET last_woken_at = now(), last_wake_result = %s WHERE id = %s',
                      (result, computer_id))


def update_wake_result(computer_id: int, result: str):
    """이미 기록한 시도의 결과만 갱신"""
    execute_audit_sql('UPDATE wake_computer SET last_wake_result = %s WHERE id = %s', (result, computer_id))
