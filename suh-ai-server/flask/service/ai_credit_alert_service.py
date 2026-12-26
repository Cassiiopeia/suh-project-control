"""
AI 크레딧 디스코드 알림 (#248): 조건 3종(낮은 잔액, 자동 수집 문제, 직접 기록 항목의 오래된 확인) > 관제소 알림
조건이 새로 생기거나 바뀔 때 1건, 해소되면 1건 (알린 조건은 DB 에 저장해 재시작해도 반복하지 않음)
"""
import logging
import threading
from datetime import datetime, timezone

from config import ai_credit_alert_config as config
from config import ai_credit_collector_config as collector_config
from config.ai_credit_config import STALE_AFTER_DAYS
from service import ai_credit_alert_state_repository as state_repository
from service import ai_credit_collector_service as collector_service
from service import ai_credit_login_service as login_service
from service import ai_credit_service as ledger_service
from service.ai_credit_collector_session_repository import STATUS_FAILED, STATUS_LOGIN_REQUIRED
from service.control_tower.alert_planner import (
    GLOBAL_SCOPE, INFRASTRUCTURE_KIND, SEVERITY_RECOVERED, Notification,
)
from service.control_tower.runtime import get_runtime
from service.control_tower.system_alerts import ConditionAlert

logger = logging.getLogger(__name__)

SCHEDULER_THREAD_NAME = 'ai-credit-alert-scheduler'
SEVERITY_WARNING = 'warning'
CONDITION_LOW_BALANCE = 'low'
CONDITION_STALE = 'stale'
CONDITION_UNSTABLE_LOGIN = 'unstable'
# 수집 상태 > 알림 제목 (그 외 상태는 알리지 않음)
COLLECT_PROBLEM_TITLES = {
    STATUS_LOGIN_REQUIRED: '다시 로그인 필요',
    STATUS_FAILED: '자동 수집 실패',
}


def evaluate_alerts(dispatcher, now: datetime):
    """장부·수집 상태 읽기 > 알림 키별 현재 조건 > 바뀐 것만 발송 > 알린 조건 저장"""
    reported_states = state_repository.list_states()
    for alert_key, condition, subject, detail in _list_current_conditions():
        _report(dispatcher, now, alert_key, reported_states.get(alert_key), condition, subject, detail)


def _list_current_conditions():
    """(알림 키, 현재 조건 또는 None, 대상 이름, 경고 (제목, 본문)) 목록"""
    for account in ledger_service.describe_ledger()['accounts']:
        name = account['display_name']
        yield (f"low:{account['id']}", CONDITION_LOW_BALANCE if account['is_low_balance'] else None,
               f'{name} 잔액', _describe_low_balance(account))
        # 자동 수집 항목이 낡는 경우는 수집 문제 알림이 담당
        is_stale_manual_account = account['is_stale'] and not account['is_auto_collected']
        yield (f"stale:{account['id']}", CONDITION_STALE if is_stale_manual_account else None,
               f'{name} 확인 시각',
               (f'[AI 크레딧] {name} 확인 필요',
                f'{STALE_AFTER_DAYS}일 넘게 확인하지 않음. 결제 화면에서 본 금액을 기록해 주세요.'))
    for provider in collector_service.describe_collector()['providers']:
        status = provider['status'] if provider['has_session'] else None
        title = COLLECT_PROBLEM_TITLES.get(status)
        label = ' · '.join(filter(None, (provider['provider_label'], provider.get('account_label'))))
        # 계정마다 한 번씩 알림 (계정 없는 줄은 제공자 이름 그대로)
        key = ':'.join(filter(None, ('collect', provider['provider'], str(provider.get('account_id') or ''))))
        # 스스로 다시 로그인하는 중이면 결과가 나온 뒤에 알림
        if login_service.is_running(provider['provider'], provider.get('account_id')):
            continue
        is_unstable = provider.get('login_loss_count', 0) > collector_config.LOGIN_LOSS_ALERT_COUNT
        yield (f'unstable:{key}', CONDITION_UNSTABLE_LOGIN if is_unstable else None, f'{label} 로그인 유지',
               (f'[AI 크레딧] {label} 로그인이 자주 풀림',
                f'{collector_config.LOGIN_LOSS_WINDOW_DAYS}일 안에 {provider.get("login_loss_count", 0)}번 풀렸습니다. 읽는 방식을 바꿔야 합니다.'))
        yield (key, status if title else None, f'{label} 자동 수집',
               (f'[AI 크레딧] {label} {title}', '관리 화면의 자동 수집 상태를 확인해 주세요.'))


def _describe_low_balance(account: dict):
    """항목 > 낮은 잔액 경고 (제목, 본문)"""
    if not account['is_low_balance']:
        return None
    currency_code = account['currency_code']
    remaining = _to_money_text(currency_code, account['remaining_amount'])
    threshold = _to_money_text(currency_code, account['low_balance_threshold_amount'])
    return (f"[AI 크레딧] {account['display_name']} 잔액 부족", f'남은 금액 {remaining} (기준 {threshold} 이하)')


def _to_money_text(currency_code: str, amount_text: str) -> str:
    return config.CURRENCY_PREFIXES.get(currency_code, currency_code + ' ') + amount_text


def _report(dispatcher, now, alert_key, reported_condition, condition, subject, detail):
    """이전에 알린 조건과 비교 발송 > 알린 조건이 바뀌었으면 저장 (발송 실패는 다음 점검에 재시도)"""
    if condition == reported_condition:
        return

    def build_alert(_condition, moment):
        title, body = detail
        return _to_notification(SEVERITY_WARNING, title, body, alert_key, condition, moment)

    def build_recovery(_previous_condition, moment):
        return _to_notification(SEVERITY_RECOVERED, f'[AI 크레딧] {subject} 알림 해소',
                                '알렸던 조건이 해소됨', alert_key, SEVERITY_RECOVERED, moment)

    alert = ConditionAlert(dispatcher, build_alert, build_recovery, reported_condition)
    alert.report(condition, now)
    if alert.reported_condition == reported_condition:
        return
    if alert.reported_condition is None:
        state_repository.delete_state(alert_key)
    else:
        state_repository.save_state(alert_key, alert.reported_condition)


def _to_notification(severity, title, body, alert_key, condition, now) -> Notification:
    return Notification(GLOBAL_SCOPE, INFRASTRUCTURE_KIND, severity, title, body, (),
                        f'ai-credit:{alert_key}:{condition}:{now.isoformat()}', link_url=config.ADMIN_PAGE_URL)


def start_ai_credit_alerts() -> threading.Thread:
    """데몬 스레드로 주기 점검 시작 (관제소 런타임이 없으면 그 회차는 건너뜀)"""
    stop_event = threading.Event()

    def run_scheduler() -> None:
        wait_seconds = config.CHECK_FIRST_RUN_DELAY_SECONDS
        while not stop_event.wait(wait_seconds):
            wait_seconds = config.CHECK_INTERVAL_SECONDS
            try:
                runtime = get_runtime()
                if runtime is not None:
                    evaluate_alerts(runtime.dispatcher, datetime.now(timezone.utc))
            except Exception as error:  # 예외는 기록만 하고 다음 주기 계속
                logger.warning('[ai credit alert] check failed : %s', type(error).__name__)

    thread = threading.Thread(target=run_scheduler, daemon=True, name=SCHEDULER_THREAD_NAME)
    thread.start()
    return thread
