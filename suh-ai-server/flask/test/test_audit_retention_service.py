"""test_audit_retention_service.py"""
from unittest.mock import patch, MagicMock

from service.audit_retention_service import (
    AUDIT_LOG_RETENTION_DAYS, purge_expired_audit_logs,
)

URL = 'postgresql://user:secret@suh-project.synology.me:5430/suh_ai_server'


def _mock_conn(deleted_row_count=0):
    conn = MagicMock()
    cursor = MagicMock()
    cursor.rowcount = deleted_row_count
    conn.cursor.return_value.__enter__ = MagicMock(return_value=cursor)
    conn.cursor.return_value.__exit__ = MagicMock(return_value=False)
    conn.__enter__ = MagicMock(return_value=conn)
    conn.__exit__ = MagicMock(return_value=False)
    return conn, cursor


def test_purge_deletes_rows_older_than_retention(monkeypatch):
    monkeypatch.setenv('AUDIT_DATABASE_URL', URL)
    conn, cursor = _mock_conn(deleted_row_count=7)
    with patch('service.audit_retention_service.psycopg2.connect', return_value=conn):
        assert purge_expired_audit_logs() == 7
    sql, params = cursor.execute.call_args[0]
    assert 'DELETE FROM audit_log' in sql
    assert 'occurred_at <' in sql
    assert params == (AUDIT_LOG_RETENTION_DAYS,)
    conn.close.assert_called_once()
