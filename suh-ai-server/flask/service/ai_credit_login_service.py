"""
AI 크레딧 "다시 로그인": 줄별 작업 1개 > 메일 링크·코드 로그인 > 새 세션으로 잔액 확인 > 저장
단계와 실패 사유는 메모리에 두고 상태 조회가 읽음 (화면 문구는 ai-credit-collector.js)
"""
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import partial

from config import ai_credit_collector_config as config
from service import ai_credit_collector_service as collector_service
from service import ai_credit_login_browser_client as browser_client
from service import ai_credit_collector_session_repository as session_repository
from service import claude_login_account_service as account_service
from service.claude_login_mail_client import (
    CONSOLE_MAGIC_LINK_PATTERN, MailClientError, find_new_login_code_mail, find_new_magic_link_mail)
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
# (제공자, 줄의 계정 키) > {'step', 'failure_reason', 'finished_at'}
_jobs = {}
# (제공자, 로그인 계정) > 이미 연 로그인 메일 id (바로 다시 눌러도 쓴 링크를 집지 않음)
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


def to_job_key(provider: str, login_account_id: int) -> tuple:
    """작업이 붙는 줄: 계정별 제공자는 계정, 그 밖은 제공자 한 줄"""
    is_row_per_account = provider == config.ROW_PER_ACCOUNT_PROVIDER
    return provider, login_account_id if is_row_per_account else session_repository.NO_ACCOUNT_KEY


def get_job(provider: str, account_key: int):
    with _lock:
        job = _jobs.get((provider, account_key))
        return dict(job) if job else None


def is_running(provider: str, account_key: int) -> bool:
    job = get_job(provider, account_key)
    return bool(job) and job['step'] in RUNNING_STEPS


def start_login(provider: str, login_account_id: int) -> bool:
    """백그라운드 로그인 시작 > 시작 여부 (같은 줄이 진행 중이면 False, 계정·제공자 없으면 예외)"""
    if provider not in config.LOGIN_PROVIDERS:
        raise collector_service.CollectorValidationError('invalid_provider')
    account = account_service.find_account(login_account_id)
    if account is None:
        raise account_service.AccountNotFoundError(login_account_id)
    job_key = to_job_key(provider, account.id)
    with _lock:
        if job_key in _jobs and _jobs[job_key]['step'] in RUNNING_STEPS:
            return False
        _jobs[job_key] = {'step': STEP_OPENING, 'failure_reason': None, 'finished_at': None}
    run_in_background(lambda: _run_login(provider, account), LOGIN_THREAD_NAME)
    return True


def _run_login(provider: str, account):
    """복호화 > 로그인 > 새 세션으로 잔액 확인·저장 > 단계 확정"""
    job_key = to_job_key(provider, account.id)
    try:
        credential = account_service.load_credential(account)
        storage_state = _log_in(provider, credential, job_key)
        _set_step(job_key, STEP_READING)
        try:
            # 잔액을 읽지 못한 세션은 저장하지 않음 (쓰던 세션 유지)
            collector_service.collect_new_session(provider, job_key[1], account.id, storage_state)
        except Exception as error:
            raise BalanceNotReadError() from error
        _set_step(job_key, STEP_DONE)
        logger.info('[ai credit login] ok : provider=%s account=%s', provider, account.id)
    except Exception as error:  # 작업 스레드가 조용히 죽지 않게 사유를 남김
        reason = next((reason for kind, reason in FAILURE_REASONS if isinstance(error, kind)), 'unexpected')
        logger.warning('[ai credit login] failed : provider=%s account=%s %s %s',
                       provider, account.id, reason, type(error.__cause__ or error).__name__)
        _set_step(job_key, STEP_FAILED, reason)


def _log_in(provider: str, credential, job_key: tuple) -> dict:
    """제공자별 메일 로그인 > 세션"""
    if provider == 'openai':
        return browser_client.log_in_with_mail_code(
            credential.gmail_address, lambda: _wait_for_mail(job_key, credential, find_new_login_code_mail).code)
    find_link_mail = partial(find_new_magic_link_mail, link_pattern=CONSOLE_MAGIC_LINK_PATTERN)
    return browser_client.log_in_with_mail_link(
        credential.gmail_address, lambda: _wait_for_mail(job_key, credential, find_link_mail).magic_link)


def _wait_for_mail(job_key: tuple, credential, find_mail):
    """이 작업 시작 뒤에 온 로그인 메일 (계정마다 메일함이 달라 서로의 메일을 쓰지 않음)"""
    _set_step(job_key, STEP_WAITING_MAIL)
    accept_after = datetime.now(timezone.utc) - timedelta(seconds=config.LOGIN_MAIL_CLOCK_SKEW_SECONDS)
    deadline = time.monotonic() + config.LOGIN_MAIL_WAIT_SECONDS
    used_message_ids = _used_message_ids.setdefault((job_key[0], credential.account_id), set())
    while time.monotonic() < deadline:
        mail = find_mail(credential.gmail_address, credential.app_password, accept_after, used_message_ids)
        if mail:
            used_message_ids.add(mail.message_id)
            _set_step(job_key, STEP_LOGGING_IN)
            return mail
        time.sleep(config.LOGIN_MAIL_POLL_SECONDS)
    raise MailNotArrivedError()


def _set_step(job_key: tuple, step: str, failure_reason: str = None):
    with _lock:
        _jobs[job_key] = {
            'step': step, 'failure_reason': failure_reason,
            'finished_at': datetime.now(timezone.utc).isoformat() if step in (STEP_DONE, STEP_FAILED) else None,
        }
