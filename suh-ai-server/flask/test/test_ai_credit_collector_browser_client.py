"""test_ai_credit_collector_browser_client.py — 내부 조회 응답 > 잔액 변환 (브라우저 없이 검증, #237)"""
from decimal import Decimal

import pytest

from config import ai_credit_collector_config as collector_config
from service import ai_credit_collector_browser_client as browser_client

ANTHROPIC_ORGANIZATIONS = [
    {'uuid': 'org-subscription', 'name': "user's Organization", 'billing_type': 'stripe_subscription'},
    {'uuid': 'org-prepaid', 'name': 'Saechan', 'billing_type': 'prepaid'},
]
OPENAI_LOGIN_PAYLOAD = {'user': {
    'session': {'sensitive_id': 'sess-test-key'},
    'orgs': {'data': [{'id': 'org-a', 'title': 'Personal', 'personal': False},
                      {'id': 'org-b', 'title': 'Personal', 'personal': True}]}}}


def test_anthropic_reads_only_prepaid_organizations():
    selected = browser_client.select_anthropic_prepaid_organizations(ANTHROPIC_ORGANIZATIONS + ['broken'])
    assert [organization['uuid'] for organization in selected] == ['org-prepaid']


def test_anthropic_balance_converts_cents():
    balance = browser_client.to_anthropic_balance(ANTHROPIC_ORGANIZATIONS[1], {'amount': 1234, 'currency': 'USD'})
    assert balance == browser_client.CollectedBalance('org-prepaid', 'Saechan', Decimal('12.34'), 'USD', True)


def test_anthropic_balance_format_change_raises_browser_error():
    with pytest.raises(browser_client.CollectorBrowserError):
        browser_client.to_anthropic_balance(ANTHROPIC_ORGANIZATIONS[1], {'balance': 'x'})


def test_openai_login_payload_gives_session_key_and_organizations():
    session_key, organizations = browser_client.parse_openai_login_payload(OPENAI_LOGIN_PAYLOAD)
    assert session_key == 'sess-test-key'
    assert organizations == [{'id': 'org-a', 'title': 'Personal'}, {'id': 'org-b', 'title': 'Personal'}]


def test_openai_login_payload_without_session_means_login_required():
    payload = {'user': {'session': {'sensitive_id': None}, 'orgs': {'data': []}}}
    with pytest.raises(browser_client.CollectorLoginRequiredError):
        browser_client.parse_openai_login_payload(payload)
    with pytest.raises(browser_client.CollectorBrowserError):
        browser_client.parse_openai_login_payload({'user': {}})


def test_openai_balance_marks_organizations_that_never_had_credits():
    funded = browser_client.to_openai_balance({'id': 'org-a', 'title': 'Personal'},
                                              {'total_available': 12.34567891, 'total_granted': 50.0})
    empty = browser_client.to_openai_balance({'id': 'org-b', 'title': 'Personal'},
                                             {'total_available': 0, 'total_granted': 0})
    assert (funded.remaining_amount, funded.has_credit_history) == (Decimal('12.34567891'), True)
    assert (empty.remaining_amount, empty.has_credit_history) == (Decimal('0'), False)
    with pytest.raises(browser_client.CollectorBrowserError):
        browser_client.to_openai_balance({'id': 'org-a', 'title': 'Personal'}, {'error': 'x'})


def test_every_collector_provider_has_a_reader_and_a_ledger_provider():
    """수집 대상 3곳의 키가 어긋나면 수집이 조용히 빠짐: 쿠키 도메인 <-> 읽기 함수 <-> 장부 제공자"""
    from config.ai_credit_config import find_provider
    assert set(browser_client.BALANCE_READERS) == set(collector_config.COLLECTOR_COOKIE_DOMAINS)
    for provider_code in collector_config.COLLECTOR_COOKIE_DOMAINS:
        assert find_provider(provider_code) is not None
