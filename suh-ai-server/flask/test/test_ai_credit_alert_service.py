"""AI 크레딧 디스코드 알림 (#248): 조건 판정, 중복 방지, 해소 안내, 발송 실패 재시도"""
from datetime import datetime, timezone

import pytest

from service import ai_credit_alert_service as alert_service

NOW = datetime(2026, 1, 10, tzinfo=timezone.utc)


class FakeDispatcher:
    def __init__(self, is_sent=True):
        self.sent = []
        self.is_sent = is_sent

    def dispatch(self, notification):
        self.sent.append(notification)
        return self.is_sent

    def is_delivery_configured(self):
        return True


@pytest.fixture
def world(monkeypatch):
    """장부·수집 상태·알림 상태 저장소를 메모리로 대체"""
    data = {'accounts': [], 'providers': [], 'states': {}}
    monkeypatch.setattr(alert_service.ledger_service, 'describe_ledger', lambda: {'accounts': data['accounts']})
    monkeypatch.setattr(alert_service.collector_service, 'describe_collector',
                        lambda: {'providers': data['providers']})
    monkeypatch.setattr(alert_service.state_repository, 'list_states', lambda: dict(data['states']))
    monkeypatch.setattr(alert_service.state_repository, 'save_state',
                        lambda key, condition: data['states'].__setitem__(key, condition))
    monkeypatch.setattr(alert_service.state_repository, 'delete_state', lambda key: data['states'].pop(key, None))
    return data


def account(**overrides):
    return {'id': 1, 'display_name': 'Sample', 'currency_code': 'USD', 'remaining_amount': '3.00',
            'low_balance_threshold_amount': '10.00', 'is_low_balance': False, 'is_stale': False,
            'is_auto_collected': False, **overrides}


def provider(status, has_session=True):
    return {'provider': 'openai', 'provider_label': 'OpenAI Platform', 'has_session': has_session,
            'status': status}


def test_low_balance_alerts_once_to_admin_channel(world):
    world['accounts'] = [account(is_low_balance=True)]
    dispatcher = FakeDispatcher()
    alert_service.evaluate_alerts(dispatcher, NOW)
    # 금액이 더 줄어도 같은 조건이면 다시 보내지 않음
    world['accounts'] = [account(is_low_balance=True, remaining_amount='2.00')]
    alert_service.evaluate_alerts(dispatcher, NOW)
    assert len(dispatcher.sent) == 1
    sent = dispatcher.sent[0]
    assert (sent.scope, sent.kind, sent.severity) == ('global', 'alert', 'warning')
    assert 'US$3.00' in sent.body and 'US$10.00' in sent.body


def test_low_balance_recovery_notice_clears_state(world):
    world['states'] = {'low:1': 'low'}
    world['accounts'] = [account()]
    dispatcher = FakeDispatcher()
    alert_service.evaluate_alerts(dispatcher, NOW)
    assert [sent.severity for sent in dispatcher.sent] == ['recovered']
    assert world['states'] == {}


@pytest.mark.parametrize('status, expected_word', [('login_required', '다시 로그인'), ('failed', '수집 실패')])
def test_collection_problem_alerts(world, status, expected_word):
    world['providers'] = [provider(status)]
    dispatcher = FakeDispatcher()
    alert_service.evaluate_alerts(dispatcher, NOW)
    assert expected_word in dispatcher.sent[0].title
    assert world['states'] == {'collect:openai': status}


@pytest.mark.parametrize('collector_row', [provider('ok'), provider('never'), provider(None, has_session=False)])
def test_healthy_collector_is_silent(world, collector_row):
    world['providers'] = [collector_row]
    dispatcher = FakeDispatcher()
    alert_service.evaluate_alerts(dispatcher, NOW)
    assert dispatcher.sent == []


def test_stale_only_for_manual_accounts(world):
    world['accounts'] = [account(id=1, is_stale=True), account(id=2, is_stale=True, is_auto_collected=True)]
    dispatcher = FakeDispatcher()
    alert_service.evaluate_alerts(dispatcher, NOW)
    assert list(world['states']) == ['stale:1']


def test_failed_send_is_retried(world):
    world['accounts'] = [account(is_low_balance=True)]
    dispatcher = FakeDispatcher(is_sent=False)
    alert_service.evaluate_alerts(dispatcher, NOW)
    alert_service.evaluate_alerts(dispatcher, NOW)
    assert len(dispatcher.sent) == 2 and world['states'] == {}
