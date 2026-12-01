"""test_ai_credit_collector_router.py — 자동 수집 API 응답·오류 코드·감사 기록 (세션 내용 미기록, #237)"""
from unittest.mock import patch

import pytest
from flask import Flask

from service import ai_credit_collector_service as collector_service
from service.audit_database_executor import AuditDatabaseUnavailableError
from service.audit_service import AuditAction

SERVICE = 'router.ai_credit_collector_router.collector_service'
AUDIT_RECORD = 'util.audit_helper.audit_service.record'
STORAGE_STATE = {'cookies': [{'name': 'sessionKey', 'value': 'very-secret-cookie', 'domain': '.claude.com'}]}


@pytest.fixture
def client():
    from router.ai_credit_collector_router import ai_credit_collector_bp
    app = Flask(__name__)
    app.register_blueprint(ai_credit_collector_bp)
    return app.test_client()


def test_status_returns_description(client):
    description = {'providers': [], 'is_running': False, 'is_secret_configured': True, 'interval_hours': 6}
    with patch(f'{SERVICE}.describe_collector', return_value=description):
        resp = client.get('/ai-credit/collector')
    assert (resp.status_code, resp.get_json()) == (200, description)


def test_upload_session_audits_cookie_count_only(client):
    with patch(f'{SERVICE}.save_session', return_value={'provider': 'anthropic', 'cookie_count': 1}) as save, \
            patch(AUDIT_RECORD) as record:
        resp = client.put('/ai-credit/collector/sessions/anthropic', json={'storage_state': STORAGE_STATE})
    assert resp.status_code == 200
    assert save.call_args.args == ('anthropic', STORAGE_STATE)
    assert record.call_args.args[1] == AuditAction.AI_CREDIT_SESSION_UPLOAD
    assert record.call_args.args[3] == {'provider': 'anthropic', 'cookie_count': 1}
    assert 'very-secret-cookie' not in repr(record.call_args)
    assert 'very-secret-cookie' not in resp.get_data(as_text=True)


@pytest.mark.parametrize('error, status, code', [
    (collector_service.CollectorValidationError('no_provider_cookies'), 400, 'no_provider_cookies'),
    (collector_service.CollectorSecretNotConfiguredError(), 400, 'secret_not_configured'),
    (AuditDatabaseUnavailableError('down'), 503, 'store_unavailable'),
])
def test_upload_session_errors_map_to_json_and_audit_failure(client, error, status, code):
    with patch(f'{SERVICE}.save_session', side_effect=error), patch(AUDIT_RECORD) as record:
        resp = client.put('/ai-credit/collector/sessions/anthropic', json={'storage_state': STORAGE_STATE})
    assert (resp.status_code, resp.get_json()['error']) == (status, code)
    assert record.call_args.kwargs['success'] is False
    assert 'very-secret-cookie' not in repr(record.call_args)


def test_delete_missing_session_returns_404(client):
    with patch(f'{SERVICE}.delete_session', side_effect=collector_service.CollectorSessionNotFoundError('openai')), \
            patch(AUDIT_RECORD):
        resp = client.delete('/ai-credit/collector/sessions/openai')
    assert (resp.status_code, resp.get_json()['error']) == (404, 'session_not_found')


def test_run_returns_202_and_audits_whether_it_started(client):
    with patch(f'{SERVICE}.start_collection', return_value=False), patch(AUDIT_RECORD) as record:
        resp = client.post('/ai-credit/collector/run')
    assert (resp.status_code, resp.get_json()) == (202, {'is_started': False})
    assert record.call_args.args[1] == AuditAction.AI_CREDIT_COLLECT_RUN
    assert record.call_args.args[3] == {'is_started': False}
