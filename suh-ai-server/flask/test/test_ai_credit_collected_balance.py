"""test_ai_credit_collected_balance.py — 자동 수집 잔액의 장부 반영: 항목 연결·추가, 변동 시에만 이력 (#237)"""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from service import ai_credit_collector_browser_client as browser_client
from service import ai_credit_collector_http_client as http_client
from service import ai_credit_service as service
from service.ai_credit_repository import AiCreditAccount, DuplicateAiCreditAccountError

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)


def build_account(account_id, provider='openai', display_name='OpenAI Platform', remaining_amount=None,
                  external_account_id=None):
    return AiCreditAccount(account_id, provider, display_name, '', 'USD', remaining_amount, None, '',
                           None, NOW, NOW, external_account_id)


class FakeLedgerRepository:
    DuplicateAiCreditAccountError = DuplicateAiCreditAccountError

    def __init__(self, accounts=()):
        self.accounts = {account.id: account for account in accounts}
        self.recorded = []
        self.touched = []

    def find_account(self, account_id):
        return self.accounts.get(account_id)

    def find_account_by_external_id(self, provider, external_account_id):
        return next((account for account in self.accounts.values()
                     if account.provider == provider and account.external_account_id == external_account_id), None)

    def list_unlinked_accounts(self, provider):
        return [account for account in self.accounts.values()
                if account.provider == provider and account.external_account_id is None]

    def link_external_account(self, account_id, external_account_id):
        self.accounts[account_id].external_account_id = external_account_id

    def insert_account(self, **fields):
        if any(account.display_name == fields['display_name'] for account in self.accounts.values()):
            raise DuplicateAiCreditAccountError(fields['display_name'])
        account_id = max(self.accounts, default=0) + 1
        self.accounts[account_id] = build_account(account_id, fields['provider'], fields['display_name'],
                                                  external_account_id=fields['external_account_id'])
        return account_id

    def record_balance(self, account_id, remaining_amount, memo):
        self.recorded.append((account_id, remaining_amount, memo))
        self.accounts[account_id].remaining_amount = remaining_amount

    def touch_balance_checked(self, account_id):
        self.touched.append(account_id)


@pytest.fixture
def ledger(monkeypatch):
    fake = FakeLedgerRepository()
    monkeypatch.setattr(service, 'repository', fake)
    monkeypatch.setattr(service, 'current_time', lambda: NOW)
    return fake


def collect(external_account_id, amount, can_create_account=True, account_name='Personal', provider='openai'):
    return service.record_collected_balance(provider, external_account_id, account_name, Decimal(amount), 'USD',
                                            can_create_account)


def test_changed_amount_adds_history(ledger):
    ledger.accounts = {2: build_account(2, remaining_amount=Decimal('12.35'), external_account_id='org-a')}
    collect('org-a', '17.90')
    assert ledger.recorded == [(2, Decimal('17.90'), '자동 수집')] and ledger.touched == []


def test_two_manual_accounts_are_not_guessed(ledger):
    """직접 만든 항목이 여러 개면 어느 것이 그 조직인지 알 수 없음 > 새 항목 추가"""
    ledger.accounts = {1: build_account(1, display_name='OpenAI 개인'), 2: build_account(2, display_name='OpenAI 회사')}
    account = collect('org-a', '5')
    assert account['id'] == 3
    assert ledger.accounts[1].external_account_id is None and ledger.accounts[2].external_account_id is None


def test_set_cookie_expiry_is_applied_and_deletion_is_ignored():
    """만료: Max-Age 우선, 삭제용 지난 만료는 저장된 값을 덮지 않음 (#351)"""
    now = 1_000_000.0
    state = {'cookies': [{'name': 'session', 'value': 'old', 'domain': '.claude.com', 'expires': now + 10}]}
    cookie = state['cookies'][0]
    http_client.apply_set_cookies(state, 'platform.claude.com', [
        'session=new; Max-Age=3600; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/; Secure'], now)
    assert (cookie['value'], cookie['expires']) == ('new', now + 3600)
    http_client.apply_set_cookies(state, 'platform.claude.com', [
        'session=deleted; Expires=Thu, 01 Jan 1970 00:00:00 GMT', 'session=deleted; Max-Age=0'], now)
    assert (cookie['value'], cookie['expires']) == ('new', now + 3600)


def test_browser_close_failure_still_stops_driver():
    """browser.close() 가 실패해도 드라이버를 멈추고 예외를 올리지 않음 (수집 잠금 해제, #351)"""
    stopped = []

    class FailingBrowser:
        def close(self):
            raise RuntimeError('closed already')

    class Driver:
        def stop(self):
            stopped.append(True)

    shared = browser_client.SharedBrowser()
    shared._browser, shared._playwright = FailingBrowser(), Driver()
    shared.close()
    assert stopped == [True]
