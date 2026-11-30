"""test_ai_credit_collector_service.py — 세션 걸러 저장, 수집 결과 상태 기록, 장부 반영 순서 (#237)"""
import json
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from service import ai_credit_collector_service as collector_service
from service import secret_cipher as cipher
from service.ai_credit_collector_browser_client import (CollectedBalance, CollectorBrowserError,
                                                        CollectorLoginRequiredError)
from service.ai_credit_collector_session_repository import (STATUS_FAILED, STATUS_LOGIN_REQUIRED, STATUS_OK,
                                                            CollectorSessionStatus, StoredCollectorSession)

SECRET = 'test-secret'
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
OPENAI_COOKIE = {'name': 'session', 'value': 'openai-cookie-value', 'domain': '.auth.openai.com', 'path': '/'}
CHATGPT_COOKIE = {'name': 'oai-did', 'value': 'device', 'domain': 'chatgpt.com', 'path': '/'}
CLAUDE_COOKIE = {'name': 'sessionKey', 'value': 'claude-cookie-value', 'domain': '.claude.com', 'path': '/'}
GOOGLE_COOKIE = {'name': 'SID', 'value': 'google-cookie-value', 'domain': '.google.com', 'path': '/'}
LOOKALIKE_COOKIE = {'name': 'x', 'value': 'y', 'domain': 'notopenai.com', 'path': '/'}


class FakeSessionRepository:
    """메모리 세션 저장소 (암호문 그대로 보관)"""

    def __init__(self):
        self.sessions = {}
        self.results = []

    def list_session_statuses(self):
        return [CollectorSessionStatus(provider, 'never', '', None, None, NOW) for provider in sorted(self.sessions)]

    def find_session(self, provider):
        encrypted = self.sessions.get(provider)
        return StoredCollectorSession(provider, encrypted, cipher.ENCRYPTION_SCHEME) if encrypted else None

    def save_uploaded_session(self, provider, encrypted, scheme):
        self.sessions[provider] = encrypted

    def save_refreshed_session(self, provider, encrypted, scheme):
        self.sessions[provider] = encrypted

    def mark_collection_result(self, provider, status, last_error=''):
        self.results.append((provider, status, last_error))

    def delete_session(self, provider):
        return self.sessions.pop(provider, None) is not None


@pytest.fixture
def sessions(monkeypatch):
    fake = FakeSessionRepository()
    for name in ('list_session_statuses', 'find_session', 'save_uploaded_session', 'save_refreshed_session',
                 'mark_collection_result', 'delete_session'):
        monkeypatch.setattr(collector_service.session_repository, name, getattr(fake, name))
    monkeypatch.setattr(collector_service.config, 'get_session_secret', lambda: SECRET)
    return fake


def stored_state(sessions, provider):
    return json.loads(cipher.decrypt_secret_text(sessions.sessions[provider], cipher.ENCRYPTION_SCHEME, SECRET))


# 세션 올리기

def test_save_session_keeps_only_provider_cookies_and_encrypts(sessions):
    saved = collector_service.save_session('openai', {
        'cookies': [OPENAI_COOKIE, CHATGPT_COOKIE, CLAUDE_COOKIE, GOOGLE_COOKIE, LOOKALIKE_COOKIE],
        'origins': [{'origin': 'https://platform.openai.com', 'localStorage': [{'name': 'a', 'value': 'b'}]}]})
    assert saved == {'provider': 'openai', 'cookie_count': 2}
    assert b'openai-cookie-value' not in sessions.sessions['openai']
    state = stored_state(sessions, 'openai')
    assert [cookie['domain'] for cookie in state['cookies']] == ['.auth.openai.com', 'chatgpt.com']
    assert state['origins'] == []


@pytest.mark.parametrize('provider, storage_state, reason', [
    ('google_ai_studio', {'cookies': [GOOGLE_COOKIE]}, 'invalid_provider'),
    ('openai', None, 'invalid_storage_state'),
    ('openai', {'cookies': 'x'}, 'invalid_storage_state'),
    ('openai', {'cookies': [CLAUDE_COOKIE, GOOGLE_COOKIE]}, 'no_provider_cookies'),
])
def test_save_session_rejects_invalid_input(sessions, provider, storage_state, reason):
    with pytest.raises(collector_service.CollectorValidationError) as raised:
        collector_service.save_session(provider, storage_state)
    assert raised.value.reason == reason
    assert sessions.sessions == {}


def test_save_session_requires_secret(sessions, monkeypatch):
    monkeypatch.setattr(collector_service.config, 'get_session_secret', lambda: None)
    with pytest.raises(collector_service.CollectorSecretNotConfiguredError):
        collector_service.save_session('openai', {'cookies': [OPENAI_COOKIE]})


def test_delete_missing_session_raises_not_found(sessions):
    with pytest.raises(collector_service.CollectorSessionNotFoundError):
        collector_service.delete_session('openai')


# 수집

def test_collect_provider_records_balances_largest_first_and_refreshes_session(sessions, monkeypatch):
    collector_service.save_session('openai', {'cookies': [OPENAI_COOKIE]})
    rotated_cookie = dict(OPENAI_COOKIE, value='rotated-value')
    balances = [CollectedBalance('org-small', 'Personal', Decimal('0'), 'USD', False),
                CollectedBalance('org-big', 'Personal', Decimal('18.445'), 'USD', True)]
    monkeypatch.setattr(collector_service.browser_client, 'collect_balances',
                        lambda provider, state: (balances, {'cookies': [rotated_cookie, GOOGLE_COOKIE], 'origins': []}))
    recorded = []

    def record(provider, external_id, name, amount, currency, can_create_account):
        recorded.append((provider, external_id, amount, can_create_account))
        return {'id': 1} if can_create_account else None

    monkeypatch.setattr(collector_service.ai_credit_service, 'record_collected_balance', record)
    result = collector_service.collect_provider('openai')
    assert result['status'] == STATUS_OK
    assert recorded == [('openai', 'org-big', Decimal('18.445'), True), ('openai', 'org-small', Decimal('0'), False)]
    assert sessions.results == [('openai', STATUS_OK, '')]
    # 브라우저가 갱신한 쿠키로 교체, 다른 도메인 쿠키는 저장 안 함
    assert [cookie['value'] for cookie in stored_state(sessions, 'openai')['cookies']] == ['rotated-value']


@pytest.mark.parametrize('error, status, last_error', [
    (CollectorLoginRequiredError('expired'), STATUS_LOGIN_REQUIRED, 'session expired'),
    (CollectorBrowserError('browser failed: TimeoutError'), STATUS_FAILED, 'CollectorBrowserError'),
    (RuntimeError('boom with secret-looking text'), STATUS_FAILED, 'RuntimeError'),
])
def test_collect_provider_marks_failure_without_raising(sessions, monkeypatch, error, status, last_error):
    collector_service.save_session('anthropic', {'cookies': [CLAUDE_COOKIE]})

    def fail(provider, state):
        raise error

    monkeypatch.setattr(collector_service.browser_client, 'collect_balances', fail)
    result = collector_service.collect_provider('anthropic')
    assert (result['status'], result['last_error']) == (status, last_error)
    assert sessions.results == [('anthropic', status, last_error)]
    # 실패해도 올린 세션은 그대로
    assert stored_state(sessions, 'anthropic')['cookies'][0]['value'] == 'claude-cookie-value'


def test_run_collection_collects_every_stored_provider(sessions, monkeypatch):
    collector_service.save_session('openai', {'cookies': [OPENAI_COOKIE]})
    collector_service.save_session('anthropic', {'cookies': [CLAUDE_COOKIE]})
    collected = []
    monkeypatch.setattr(collector_service, 'collect_provider', lambda provider: collected.append(provider) or {})
    collector_service.run_collection()
    assert collected == ['anthropic', 'openai']
    assert collector_service.describe_collector()['is_running'] is False


def test_describe_collector_lists_every_collector_provider(sessions):
    collector_service.save_session('openai', {'cookies': [OPENAI_COOKIE]})
    description = collector_service.describe_collector()
    providers = {provider['provider']: provider for provider in description['providers']}
    assert set(providers) == {'anthropic', 'openai'}
    assert providers['openai']['has_session'] is True and providers['openai']['status'] == 'never'
    assert providers['anthropic']['has_session'] is False and providers['anthropic']['provider_label'] == 'Claude Console'
    assert description['interval_hours'] == 6
    assert 'openai-cookie-value' not in json.dumps(description)
