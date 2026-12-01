"""test_ai_credit_collected_balance.py — 자동 수집 잔액의 장부 반영: 항목 연결·추가, 변동 시에만 이력 (#237)"""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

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


def test_single_manual_account_is_linked_instead_of_creating_a_copy(ledger):
    ledger.accounts = {2: build_account(2)}
    account = collect('org-a', '12.34567891')
    assert account['id'] == 2 and account['is_auto_collected'] is True
    assert ledger.accounts[2].external_account_id == 'org-a'
    assert ledger.recorded == [(2, Decimal('12.35'), '자동 수집')]


def test_unchanged_amount_only_updates_checked_time(ledger):
    ledger.accounts = {2: build_account(2, remaining_amount=Decimal('12.35'), external_account_id='org-a')}
    collect('org-a', '12.345')
    assert ledger.recorded == [] and ledger.touched == [2]


def test_changed_amount_adds_history(ledger):
    ledger.accounts = {2: build_account(2, remaining_amount=Decimal('12.35'), external_account_id='org-a')}
    collect('org-a', '17.90')
    assert ledger.recorded == [(2, Decimal('17.90'), '자동 수집')] and ledger.touched == []


def test_new_organization_creates_account_named_after_provider_and_organization(ledger):
    ledger.accounts = {1: build_account(1, external_account_id='org-a')}
    account = collect('org-b', '5')
    assert account['display_name'] == 'OpenAI Platform · Personal'
    assert account['is_auto_collected'] is True
    assert ledger.accounts[account['id']].external_account_id == 'org-b'


def test_same_named_organizations_get_id_suffix(ledger):
    ledger.accounts = {1: build_account(1, display_name='OpenAI Platform · Personal', external_account_id='org-a')}
    account = collect('org-zzzz123456', '5')
    assert account['display_name'] == 'OpenAI Platform · Personal (123456)'


def test_organization_without_credit_history_is_skipped_unless_linked(ledger):
    ledger.accounts = {2: build_account(2)}
    assert collect('org-empty', '0', can_create_account=False) is None
    assert ledger.accounts[2].external_account_id is None and ledger.recorded == []
    ledger.accounts[2].external_account_id = 'org-empty'
    assert collect('org-empty', '0', can_create_account=False)['id'] == 2


def test_two_manual_accounts_are_not_guessed(ledger):
    """직접 만든 항목이 여러 개면 어느 것이 그 조직인지 알 수 없음 > 새 항목 추가"""
    ledger.accounts = {1: build_account(1, display_name='OpenAI 개인'), 2: build_account(2, display_name='OpenAI 회사')}
    account = collect('org-a', '5')
    assert account['id'] == 3
    assert ledger.accounts[1].external_account_id is None and ledger.accounts[2].external_account_id is None
