"""
AI 크레딧 자동 수집 (#237): 세션 올리기·삭제, 제공자별 수집 > 장부 반영 > 결과 기록, 주기 실행
세션(쿠키 묶음)은 허용 도메인 것만 남겨 암호화 저장, 평문은 메모리에서만 다루고 로그·응답·감사에 남기지 않음
"""
import json
import logging
import threading

from config import ai_credit_collector_config as config
from config.ai_credit_config import find_provider
from service import ai_credit_collector_browser_client as browser_client
from service import ai_credit_collector_session_repository as session_repository
from service import ai_credit_service
from service import secret_cipher as cipher
from service.audit_database_executor import AuditDatabaseUnavailableError
from util.background_runner import run_in_background

logger = logging.getLogger(__name__)

COLLECT_THREAD_NAME = 'ai-credit-collect'
SCHEDULER_THREAD_NAME = 'ai-credit-collect-scheduler'
SECONDS_PER_HOUR = 60 * 60
# 동시에 한 번만 수집 (수동 실행과 주기 실행이 겹치면 뒤의 것은 건너뜀)
_collection_lock = threading.Lock()


class CollectorValidationError(Exception):
    """입력 형식 오류 (reason: 화면 문구 키)"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class CollectorSecretNotConfiguredError(Exception):
    """세션 암호화 비밀 문구 미설정"""


class CollectorSessionNotFoundError(Exception):
    """제공자 세션 없음"""


def describe_collector() -> dict:
    """수집 대상 제공자별 상태 (세션 없으면 has_session false) + 실행 중 여부"""
    statuses = {status.provider: status for status in session_repository.list_session_statuses()}
    return {
        'providers': [_to_provider_status_response(provider_code, statuses.get(provider_code))
                      for provider_code in config.COLLECTOR_COOKIE_DOMAINS],
        'is_running': _collection_lock.locked(),
        'is_secret_configured': config.is_session_secret_configured(),
        'interval_hours': config.COLLECT_INTERVAL_SECONDS // SECONDS_PER_HOUR,
    }


def save_session(provider_code, storage_state) -> dict:
    """검증 > 허용 도메인 쿠키만 남김 > 암호화 저장 > 상태 (cookie_count 포함)"""
    secret = _require_secret()
    _require_collector_provider(provider_code)
    provider_state = filter_storage_state(provider_code, storage_state)
    session_repository.save_uploaded_session(provider_code, _encrypt_storage_state(provider_state, secret),
                                             cipher.ENCRYPTION_SCHEME)
    return {'provider': provider_code, 'cookie_count': len(provider_state['cookies'])}


def delete_session(provider_code) -> dict:
    _require_collector_provider(provider_code)
    if not session_repository.delete_session(provider_code):
        raise CollectorSessionNotFoundError(provider_code)
    return {'provider': provider_code}


def filter_storage_state(provider_code: str, storage_state) -> dict:
    """올린 세션 > 제공자 허용 도메인 쿠키만 (다른 사이트 쿠키는 저장하지 않음, localStorage 는 쓰지 않아 버림)"""
    cookies = storage_state.get('cookies') if isinstance(storage_state, dict) else None
    if not isinstance(cookies, list):
        raise CollectorValidationError('invalid_storage_state')
    allowed_domains = config.COLLECTOR_COOKIE_DOMAINS[provider_code]
    provider_cookies = [cookie for cookie in cookies
                        if isinstance(cookie, dict) and _is_allowed_cookie_domain(cookie.get('domain'), allowed_domains)]
    if not provider_cookies:
        raise CollectorValidationError('no_provider_cookies')
    provider_state = {'cookies': provider_cookies, 'origins': []}
    if len(json.dumps(provider_state)) > config.SESSION_MAX_BYTES:
        raise CollectorValidationError('storage_state_too_large')
    return provider_state


def start_collection() -> bool:
    """백그라운드 수집 시작 > 시작 여부 (이미 실행 중이면 False)"""
    if _collection_lock.locked():
        return False
    run_in_background(run_collection, COLLECT_THREAD_NAME)
    return True


def run_collection() -> list:
    """세션이 있는 제공자 전부 수집 > 제공자별 결과 (실행 중이면 빈 목록)"""
    if not _collection_lock.acquire(blocking=False):
        return []
    try:
        return [collect_provider(status.provider) for status in session_repository.list_session_statuses()
                if config.is_collector_provider(status.provider)]
    except AuditDatabaseUnavailableError as error:
        logger.warning('[ai credit collect] skipped : %s', error)
        return []
    finally:
        _collection_lock.release()


def collect_provider(provider_code: str) -> dict:
    """세션 복호화 > 브라우저로 읽기 > 갱신된 세션 저장 > 장부 반영 > 결과 기록 (실패도 상태로 남김)"""
    try:
        secret = _require_secret()
        stored_session = session_repository.find_session(provider_code)
        if stored_session is None:
            raise CollectorSessionNotFoundError(provider_code)
        storage_state = json.loads(cipher.decrypt_secret_text(
            stored_session.encrypted_storage_state, stored_session.encryption_scheme, secret))
        balances, refreshed_state = browser_client.collect_balances(provider_code, storage_state)
        _save_refreshed_session(provider_code, refreshed_state, secret)
        recorded_count = _record_balances(provider_code, balances)
    except browser_client.CollectorLoginRequiredError:
        return _mark_result(provider_code, session_repository.STATUS_LOGIN_REQUIRED, 'session expired')
    except Exception as error:  # 수집 1건 실패가 다른 제공자·주기 실행을 막지 않게 기록만
        return _mark_result(provider_code, session_repository.STATUS_FAILED, type(error).__name__)
    logger.info('[ai credit collect] ok : provider=%s accounts=%s', provider_code, recorded_count)
    return _mark_result(provider_code, session_repository.STATUS_OK)


def _record_balances(provider_code: str, balances: list) -> int:
    """잔액 큰 조직부터 반영 (직접 기록하던 항목은 크레딧이 있는 조직에 연결) > 반영 건수"""
    recorded_count = 0
    for balance in sorted(balances, key=lambda item: item.remaining_amount, reverse=True):
        account = ai_credit_service.record_collected_balance(
            provider_code, balance.external_account_id, balance.account_name, balance.remaining_amount,
            balance.currency_code, can_create_account=balance.has_credit_history)
        recorded_count += 1 if account else 0
    return recorded_count


def _save_refreshed_session(provider_code: str, refreshed_state: dict, secret: str):
    """브라우저가 갱신한 쿠키를 다시 저장 (만료 연장), 허용 도메인 쿠키가 없으면 기존 세션 유지"""
    try:
        provider_state = filter_storage_state(provider_code, refreshed_state)
    except CollectorValidationError:
        return
    session_repository.save_refreshed_session(provider_code, _encrypt_storage_state(provider_state, secret),
                                              cipher.ENCRYPTION_SCHEME)


def _mark_result(provider_code: str, status: str, last_error: str = '') -> dict:
    if status != session_repository.STATUS_OK:
        logger.warning('[ai credit collect] %s : provider=%s %s', status, provider_code, last_error)
    try:
        session_repository.mark_collection_result(provider_code, status, last_error)
    except AuditDatabaseUnavailableError as error:
        logger.warning('[ai credit collect] result not saved : provider=%s %s', provider_code, error)
    return {'provider': provider_code, 'status': status, 'last_error': last_error}


def _encrypt_storage_state(provider_state: dict, secret: str) -> bytes:
    return cipher.encrypt_secret_text(json.dumps(provider_state), secret)


def _is_allowed_cookie_domain(cookie_domain, allowed_domains) -> bool:
    """쿠키 도메인(.openai.com, platform.openai.com) > 허용 도메인 자신 또는 하위 도메인"""
    if not isinstance(cookie_domain, str):
        return False
    domain = cookie_domain.lstrip('.').lower()
    return any(domain == allowed or domain.endswith('.' + allowed) for allowed in allowed_domains)


def _require_secret() -> str:
    secret = config.get_session_secret()
    if not secret:
        raise CollectorSecretNotConfiguredError()
    return secret


def _require_collector_provider(provider_code):
    if not config.is_collector_provider(provider_code):
        raise CollectorValidationError('invalid_provider')


def _to_provider_status_response(provider_code: str, status) -> dict:
    """제공자 상태 > API 응답 (세션 내용 없음)"""
    def to_iso_text(moment):
        return moment.isoformat() if moment else None
    return {
        'provider': provider_code, 'provider_label': find_provider(provider_code)['label'],
        'has_session': status is not None,
        'status': status.status if status else None,
        'last_error': status.last_error if status else '',
        'last_attempted_at': to_iso_text(status.last_attempted_at) if status else None,
        'last_collected_at': to_iso_text(status.last_collected_at) if status else None,
        'uploaded_at': to_iso_text(status.uploaded_at) if status else None,
    }


def start_ai_credit_collection() -> threading.Thread:
    """데몬 스레드로 주기 수집 시작 (첫 수집은 기동 3분 뒤, 이후 6시간마다)"""
    stop_event = threading.Event()

    def run_scheduler() -> None:
        wait_seconds = config.COLLECT_FIRST_RUN_DELAY_SECONDS
        while not stop_event.wait(wait_seconds):
            wait_seconds = config.COLLECT_INTERVAL_SECONDS
            try:
                run_collection()
            except Exception as error:  # 예외는 기록만 하고 다음 주기 계속
                logger.warning('[ai credit collect] scheduler error : %s', type(error).__name__)

    thread = threading.Thread(target=run_scheduler, daemon=True, name=SCHEDULER_THREAD_NAME)
    thread.start()
    return thread
