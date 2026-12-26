"""
AI 크레딧 "다시 로그인": 계정별 작업 1개 > 메일 링크 로그인 > 세션 저장 > 바로 수집
단계와 실패 사유는 메모리에 두고 상태 조회가 읽음 (화면 문구는 ai-credit-collector.js)
"""
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from config import ai_credit_collector_config as config
from service import ai_credit_collector_service as collector_service
from service import ai_credit_login_browser_client as browser_client
from service import claude_login_account_service as account_service
from service.claude_login_mail_client import (
    CONSOLE_MAGIC_LINK_PATTERN, MailClientError, find_new_magic_link_mail)
from service.secret_cipher import SecretCipherError
from util.background_runner import run_in_background

logger = logging.getLogger(__name__)

LOGIN_THREAD_NAME = 'ai-credit-login'
# 단계: 화면 순서대로
STEP_OPENING = 'opening'
STEP_WAITING_MAIL = 'waiting_mail'
STEP_LOGGING_IN = 'logging_in'
STEP_READING = 'reading'
STEP_DONE = 'done'
STEP_FAILED = 'failed'
RUNNING_STEPS = (STEP_OPENING, STEP_WAITING_MAIL, STEP_LOGGING_IN, STEP_READING)

_lock = threading.Lock()
# account_id > {'step', 'failure_reason', 'finished_at'}
_jobs = {}
# account_id > 이미 연 로그인 메일 id (바로 다시 눌러도 쓴 링크를 집지 않음)
_used_message_ids = {}


class MailNotArrivedError(Exception):
    """기다린 시간 안에 로그인 메일이 없음"""


class BalanceNotReadError(Exception):
    """로그인은 됐지만 바로 이은 수집이 실패"""


# 예외 > 화면에 보일 실패 사유
FAILURE_REASONS = (
    (MailNotArrivedError, 'mail_timeout'),
    (BalanceNotReadError, 'read_failed'),
    (MailClientError, 'mail_error'),
    (browser_client.LoginPageBlockedError, 'page_blocked'),
    (browser_client.LoginNotCompletedError, 'not_completed'),
    (browser_client.LoginBrowserError, 'browser_error'),
    (SecretCipherError, 'secret_error'),
    (account_service.SecretNotConfiguredError, 'secret_error'),
)


def get_job(account_id: int):
    with _lock:
        job = _jobs.get(account_id)
        return dict(job) if job else None


def is_running(account_id: int) -> bool:
    job = get_job(account_id)
    return bool(job) and job['step'] in RUNNING_STEPS


def start_login(account_id: int) -> bool:
    """백그라운드 로그인 시작 > 시작 여부 (같은 계정이 진행 중이면 False, 계정 없으면 예외)"""
    account = account_service.find_account(account_id)
    if account is None:
        raise account_service.AccountNotFoundError(account_id)
    with _lock:
        if account_id in _jobs and _jobs[account_id]['step'] in RUNNING_STEPS:
            return False
        _jobs[account_id] = {'step': STEP_OPENING, 'failure_reason': None, 'finished_at': None}
    run_in_background(lambda: _run_login(account), LOGIN_THREAD_NAME)
    return True


def _run_login(account):
    """복호화 > 로그인 > 세션 저장 > 수집 > 단계 확정"""
    try:
        credential = account_service.load_credential(account)
        storage_state = browser_client.log_in_with_mail_link(
            credential.gmail_address, lambda: _wait_for_link(credential))
        _set_step(account.id, STEP_READING)
        collector_service.save_session(config.AUTO_LOGIN_PROVIDER, storage_state, account.id)
        result = collector_service.collect_session(config.AUTO_LOGIN_PROVIDER, account.id)
        if not collector_service.is_collected(result):
            raise BalanceNotReadError()
        _set_step(account.id, STEP_DONE)
        logger.info('[ai credit login] ok : account=%s', account.id)
    except Exception as error:  # 작업 스레드가 조용히 죽지 않게 사유를 남김
        reason = next((reason for kind, reason in FAILURE_REASONS if isinstance(error, kind)), 'unexpected')
        logger.warning('[ai credit login] failed : account=%s %s %s', account.id, reason, type(error).__name__)
        _set_step(account.id, STEP_FAILED, reason)


def _wait_for_link(credential) -> str:
    """이 작업 시작 뒤에 온 콘솔 로그인 링크 (계정마다 메일함이 달라 서로의 링크를 쓰지 않음)"""
    _set_step(credential.account_id, STEP_WAITING_MAIL)
    accept_after = datetime.now(timezone.utc) - timedelta(seconds=config.LOGIN_MAIL_CLOCK_SKEW_SECONDS)
    deadline = time.monotonic() + config.LOGIN_MAIL_WAIT_SECONDS
    used_message_ids = _used_message_ids.setdefault(credential.account_id, set())
    while time.monotonic() < deadline:
        mail = find_new_magic_link_mail(credential.gmail_address, credential.app_password, accept_after, used_message_ids,
                                        link_pattern=CONSOLE_MAGIC_LINK_PATTERN)
        if mail:
            used_message_ids.add(mail.message_id)
            _set_step(credential.account_id, STEP_LOGGING_IN)
            return mail.magic_link
        time.sleep(config.LOGIN_MAIL_POLL_SECONDS)
    raise MailNotArrivedError()


def _set_step(account_id: int, step: str, failure_reason: str = None):
    with _lock:
        _jobs[account_id] = {
            'step': step, 'failure_reason': failure_reason,
            'finished_at': datetime.now(timezone.utc).isoformat() if step in (STEP_DONE, STEP_FAILED) else None,
        }
