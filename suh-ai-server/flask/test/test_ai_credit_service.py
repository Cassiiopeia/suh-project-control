"""test_ai_credit_service.py — 입력 검증, 낮은 잔액·오래된 기록 판정, 통화별 합계, 잔액 기록 (#236)"""
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from config import ai_credit_config
from service import ai_credit_service as service
from service.ai_credit_repository import AiCreditAccount, AiCreditBalanceRecord

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
MIGRATION_FILE = Path(__file__).resolve().parent.parent / 'migrations' / '0006__create_ai_credit_ledger.sql'


def build_account(account_id=1, **overrides):
    values = {
        'id': account_id, 'provider': 'openai', 'display_name': 'OpenAI Platform',
        'billing_page_url': 'https://platform.openai.com/settings/organization/billing/overview',
        'currency_code': 'USD', 'remaining_amount': Decimal('12.50'),
        'low_balance_threshold_amount': Decimal('5.00'), 'memo': '',
        'balance_checked_at': NOW - timedelta(days=1), 'created_at': NOW, 'updated_at': NOW,
    }
    values.update(overrides)
    return AiCreditAccount(**values)


class FakeRepository:
    """메모리 저장소: 서비스가 넘긴 값 그대로 보관"""

    def __init__(self, accounts=()):
        self.accounts = {account.id: account for account in accounts}
        self.inserted = []
        self.updated = []
        self.recorded = []
        self.history = []

    def list_accounts(self):
        return list(self.accounts.values())

    def find_account(self, account_id):
        return self.accounts.get(account_id)

    def insert_account(self, **fields):
        self.inserted.append(fields)
        account = build_account(account_id=99, remaining_amount=None, balance_checked_at=None, **fields)
        self.accounts[account.id] = account
        return account.id

    def update_account(self, account_id, fields):
        self.updated.append((account_id, fields))
        return account_id in self.accounts

    def delete_account(self, account_id):
        return self.accounts.pop(account_id, None) is not None

    def record_balance(self, account_id, remaining_amount, memo):
        account = self.accounts.get(account_id)
        if account is None:
            return None
        self.recorded.append((account_id, remaining_amount, memo))
        previous_amount = account.remaining_amount
        account.remaining_amount = remaining_amount
        account.balance_checked_at = NOW
        return AiCreditBalanceRecord(1, account_id, previous_amount, remaining_amount, memo, NOW)

    def list_balance_history(self, account_id, limit):
        return self.history[:limit]


@pytest.fixture
def repository(monkeypatch):
    fake = FakeRepository([build_account()])
    monkeypatch.setattr(service, 'repository', fake)
    monkeypatch.setattr(service, 'current_time', lambda: NOW)
    return fake


# 조회: 판정·합계

def test_ledger_marks_low_balance_when_remaining_is_at_or_below_threshold(repository):
    repository.accounts = {
        1: build_account(1, remaining_amount=Decimal('5.00')),
        2: build_account(2, display_name='여유', remaining_amount=Decimal('5.01')),
        3: build_account(3, display_name='기준 없음', low_balance_threshold_amount=None, remaining_amount=Decimal('0')),
    }
    accounts = {account['id']: account for account in service.describe_ledger()['accounts']}
    assert accounts[1]['is_low_balance'] is True
    assert accounts[2]['is_low_balance'] is False
    assert accounts[3]['is_low_balance'] is False


def test_ledger_marks_stale_after_configured_days_and_not_when_never_recorded(repository):
    stale_days = ai_credit_config.STALE_AFTER_DAYS
    repository.accounts = {
        1: build_account(1, balance_checked_at=NOW - timedelta(days=stale_days, minutes=1)),
        2: build_account(2, display_name='최근', balance_checked_at=NOW - timedelta(days=stale_days - 1)),
        3: build_account(3, display_name='기록 없음', remaining_amount=None, balance_checked_at=None),
    }
    ledger = service.describe_ledger()
    accounts = {account['id']: account for account in ledger['accounts']}
    assert accounts[1]['is_stale'] is True
    assert accounts[2]['is_stale'] is False
    assert accounts[3]['is_stale'] is False
    assert accounts[3]['remaining_amount'] is None
    assert ledger['stale_after_days'] == stale_days


def test_ledger_totals_are_grouped_by_currency_and_skip_unrecorded(repository):
    repository.accounts = {
        1: build_account(1, remaining_amount=Decimal('12.50')),
        2: build_account(2, display_name='둘', remaining_amount=Decimal('0.25')),
        3: build_account(3, display_name='원화', currency_code='KRW', remaining_amount=Decimal('10000')),
        4: build_account(4, display_name='기록 없음', remaining_amount=None, balance_checked_at=None),
    }
    totals = {total['currency_code']: total for total in service.describe_ledger()['totals']}
    assert totals['USD'] == {'currency_code': 'USD', 'total_amount': '12.75', 'account_count': 2}
    assert totals['KRW']['total_amount'] == '10000.00'


def test_ledger_serves_provider_and_currency_choices_from_config(repository):
    ledger = service.describe_ledger()
    assert [provider['code'] for provider in ledger['providers']] == [p['code'] for p in ai_credit_config.PROVIDERS]
    assert ledger['currency_codes'] == list(ai_credit_config.CURRENCY_CODES)
    assert ledger['accounts'][0]['provider_label'] == 'OpenAI Platform'
    # 금액은 소수 오차 없이 문자열
    assert ledger['accounts'][0]['remaining_amount'] == '12.50'


# 항목 추가·수정·삭제

def test_create_account_normalizes_and_stores(repository):
    created = service.create_account({
        'provider': 'google_ai_studio', 'display_name': '  Gemini 개인  ',
        'billing_page_url': ' https://aistudio.google.com/usage?tab=billing ',
        'currency_code': 'usd', 'low_balance_threshold_amount': '3', 'memo': None})
    assert repository.inserted == [{
        'provider': 'google_ai_studio', 'display_name': 'Gemini 개인',
        'billing_page_url': 'https://aistudio.google.com/usage?tab=billing',
        'currency_code': 'USD', 'low_balance_threshold_amount': Decimal('3.00'), 'memo': ''}]
    assert created['id'] == 99
    assert created['remaining_amount'] is None


@pytest.mark.parametrize('body, reason', [
    ({'provider': 'unknown', 'display_name': 'a'}, 'invalid_provider'),
    ({'provider': 'openai', 'display_name': '   '}, 'invalid_display_name'),
    ({'provider': 'openai', 'display_name': 'a' * 101}, 'invalid_display_name'),
    ({'provider': 'openai', 'display_name': 'a', 'billing_page_url': 'javascript:alert(1)'}, 'invalid_billing_page_url'),
    ({'provider': 'openai', 'display_name': 'a', 'currency_code': 'BTC'}, 'invalid_currency_code'),
    ({'provider': 'openai', 'display_name': 'a', 'low_balance_threshold_amount': '-1'}, 'invalid_threshold_amount'),
    ({'provider': 'openai', 'display_name': 'a', 'memo': 'm' * 501}, 'invalid_memo'),
])
def test_create_account_rejects_invalid_input(repository, body, reason):
    with pytest.raises(service.AiCreditValidationError) as raised:
        service.create_account(body)
    assert raised.value.reason == reason
    assert repository.inserted == []


def test_update_account_changes_only_passed_fields_and_can_clear_threshold(repository):
    service.update_account(1, {'low_balance_threshold_amount': None, 'memo': '팀 공용'})
    assert repository.updated == [(1, {'low_balance_threshold_amount': None, 'memo': '팀 공용'})]


def test_update_account_ignores_currency_change(repository):
    """통화는 추가할 때만 정함 (이력 금액에 통화가 없어 바꾸면 과거 값이 틀어짐)"""
    service.update_account(1, {'currency_code': 'KRW', 'display_name': '새 이름'})
    assert repository.updated == [(1, {'display_name': '새 이름'})]


def test_update_and_delete_missing_account_raise_not_found(repository):
    with pytest.raises(service.AiCreditAccountNotFoundError):
        service.update_account(404, {'memo': 'x'})
    with pytest.raises(service.AiCreditAccountNotFoundError):
        service.delete_account(404)


def test_delete_account_returns_deleted_account(repository):
    deleted = service.delete_account(1)
    assert deleted['display_name'] == 'OpenAI Platform'
    assert repository.accounts == {}


# 잔액 기록·이력

def test_record_balance_stores_amount_and_reports_previous(repository):
    result = service.record_balance(1, '7.129', '  충전 전  ')
    assert repository.recorded == [(1, Decimal('7.13'), '충전 전')]
    assert result['previous_amount'] == '12.50'
    assert result['account']['remaining_amount'] == '7.13'


@pytest.mark.parametrize('amount', [None, '', 'abc', '-0.01', True, 'NaN', 'Infinity', '1000000000000'])
def test_record_balance_rejects_invalid_amount(repository, amount):
    with pytest.raises(service.AiCreditValidationError) as raised:
        service.record_balance(1, amount, '')
    assert raised.value.reason == 'invalid_amount'
    assert repository.recorded == []


def test_record_balance_for_missing_account_raises_not_found(repository):
    with pytest.raises(service.AiCreditAccountNotFoundError):
        service.record_balance(404, '1', '')


def test_balance_history_reports_change_amount(repository):
    repository.history = [
        AiCreditBalanceRecord(2, 1, Decimal('12.50'), Decimal('7.13'), '사용', NOW),
        AiCreditBalanceRecord(1, 1, None, Decimal('12.50'), '', NOW - timedelta(days=3)),
    ]
    history = service.list_balance_history(1)
    assert history[0]['change_amount'] == '-5.37'
    assert history[0]['memo'] == '사용'
    # 첫 기록은 이전 값이 없어 변화량도 없음
    assert history[1]['previous_amount'] is None
    assert history[1]['change_amount'] is None


# 단일 원본: 마이그레이션 기본 항목 <-> config 제공자

def test_migration_seed_matches_provider_config():
    """SQL 은 config 를 읽지 못해 사본이 생김 > 제공자 코드·표시 이름·결제 화면 주소 일치 검사"""
    seeded_rows = re.findall(r"\('([a-z_]+)', '([^']+)', '([^']+)'\)", MIGRATION_FILE.read_text(encoding='utf-8'))
    assert len(seeded_rows) == 3
    providers = {provider['code']: provider for provider in ai_credit_config.PROVIDERS}
    for provider_code, display_name, billing_page_url in seeded_rows:
        assert providers[provider_code]['label'] == display_name
        assert providers[provider_code]['default_billing_page_url'] == billing_page_url
