"""test_ai_credit_router.py — AI 크레딧 장부 API 응답·오류 코드·감사 기록 (#236)"""
from unittest.mock import patch

import pytest
from flask import Flask

from service import ai_credit_service as service
from service.ai_credit_repository import DuplicateAiCreditAccountError
from service.audit_database_executor import AuditDatabaseUnavailableError
from service.audit_service import AuditAction, AuditCategory

SERVICE = 'router.ai_credit_router.ai_credit_service'
AUDIT_RECORD = 'util.audit_helper.audit_service.record'
ACCOUNT_RESPONSE = {
    'id': 1, 'provider': 'openai', 'provider_label': 'OpenAI Platform', 'display_name': 'OpenAI Platform',
    'billing_page_url': 'https://platform.openai.com/settings/organization/billing/overview',
    'currency_code': 'USD', 'remaining_amount': '7.13', 'low_balance_threshold_amount': '5.00', 'memo': '',
    'balance_checked_at': '2026-11-26T12:00:00+00:00', 'is_low_balance': False, 'is_stale': False,
}


@pytest.fixture
def client():
    from router.ai_credit_router import ai_credit_bp
    app = Flask(__name__)
    app.register_blueprint(ai_credit_bp)
    return app.test_client()


def recorded_actions(record):
    return [(call.args[0], call.args[1]) for call in record.call_args_list]


def test_list_accounts_returns_ledger_without_audit(client):
    ledger = {'accounts': [ACCOUNT_RESPONSE], 'totals': [], 'providers': [], 'currency_codes': ['USD'],
              'stale_after_days': 7}
    with patch(f'{SERVICE}.describe_ledger', return_value=ledger), patch(AUDIT_RECORD) as record:
        resp = client.get('/ai-credit/accounts')
    assert resp.status_code == 200
    assert resp.get_json() == ledger
    assert record.call_count == 0


def test_create_account_returns_201_and_audits(client):
    body = {'provider': 'openai', 'display_name': 'OpenAI Platform'}
    with patch(f'{SERVICE}.create_account', return_value=ACCOUNT_RESPONSE) as create, \
            patch(AUDIT_RECORD) as record:
        resp = client.post('/ai-credit/accounts', json=body)
    assert resp.status_code == 201
    assert create.call_args.args == (body,)
    assert recorded_actions(record) == [(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_ACCOUNT_CREATE)]
    assert record.call_args.args[3]['account_id'] == 1


def test_update_account_audits_changed_field_names(client):
    with patch(f'{SERVICE}.update_account', return_value=ACCOUNT_RESPONSE) as update, \
            patch(AUDIT_RECORD) as record:
        resp = client.put('/ai-credit/accounts/1', json={'memo': '팀 공용', 'low_balance_threshold_amount': None})
    assert resp.status_code == 200
    assert update.call_args.args == (1, {'memo': '팀 공용', 'low_balance_threshold_amount': None})
    assert record.call_args.args[3]['changed_fields'] == ['low_balance_threshold_amount', 'memo']


def test_delete_account_audits_display_name(client):
    with patch(f'{SERVICE}.delete_account', return_value=ACCOUNT_RESPONSE), patch(AUDIT_RECORD) as record:
        resp = client.delete('/ai-credit/accounts/1')
    assert resp.status_code == 200
    assert recorded_actions(record) == [(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_ACCOUNT_DELETE)]
    assert record.call_args.args[3]['display_name'] == 'OpenAI Platform'


def test_record_balance_audits_previous_and_new_amount(client):
    result = {'account': ACCOUNT_RESPONSE, 'previous_amount': '12.50'}
    with patch(f'{SERVICE}.record_balance', return_value=result) as record_balance, \
            patch(AUDIT_RECORD) as record:
        resp = client.post('/ai-credit/accounts/1/balance', json={'remaining_amount': '7.13', 'memo': '사용'})
    assert resp.status_code == 200
    assert record_balance.call_args.args == (1, '7.13', '사용')
    assert recorded_actions(record) == [(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_BALANCE_RECORD)]
    detail = record.call_args.args[3]
    assert (detail['previous_amount'], detail['remaining_amount'], detail['currency_code']) == ('12.50', '7.13', 'USD')


def test_balance_history_returns_records(client):
    history = [{'id': 2, 'previous_amount': '12.50', 'remaining_amount': '7.13', 'change_amount': '-5.37',
                'memo': '사용', 'recorded_at': '2026-11-26T12:00:00+00:00'}]
    with patch(f'{SERVICE}.list_balance_history', return_value=history) as list_history:
        resp = client.get('/ai-credit/accounts/1/history')
    assert resp.status_code == 200
    assert resp.get_json() == {'history': history}
    assert list_history.call_args.args == (1,)


@pytest.mark.parametrize('error, status, code', [
    (service.AiCreditValidationError('invalid_amount'), 400, 'invalid_amount'),
    (service.AiCreditAccountNotFoundError(1), 404, 'account_not_found'),
    (DuplicateAiCreditAccountError('OpenAI Platform'), 409, 'duplicate_account'),
    (AuditDatabaseUnavailableError('down'), 503, 'store_unavailable'),
])
def test_errors_map_to_json_and_audit_failure(client, error, status, code):
    with patch(f'{SERVICE}.record_balance', side_effect=error), patch(AUDIT_RECORD) as record:
        resp = client.post('/ai-credit/accounts/1/balance', json={'remaining_amount': 'x'})
    assert resp.status_code == status
    assert resp.get_json()['error'] == code
    assert record.call_args.kwargs['success'] is False


def test_list_accounts_reports_store_unavailable(client):
    with patch(f'{SERVICE}.describe_ledger', side_effect=AuditDatabaseUnavailableError('down')):
        resp = client.get('/ai-credit/accounts')
    assert resp.status_code == 503
    assert resp.get_json()['error'] == 'store_unavailable'
