"""
AI 크레딧 자동 수집 (#237): (제공자, 로그인 계정)별 세션 저장·삭제 > 수집 > 장부 반영 > 결과 기록, 주기 실행
만료된 Claude·OpenAI 세션은 하루 한 번 스스로 다시 로그인
세션(쿠키 묶음)은 허용 도메인 것만 남겨 암호화 저장, 평문은 메모리에서만 다루고 로그·응답·감사에 남기지 않음
"""
import json
import logging
import threading
from datetime import datetime, timedelta, timezone

from config import ai_credit_collector_config as config
from config.ai_credit_config import find_provider
from service import ai_credit_collector_browser_client as browser_client
from service import ai_credit_collector_http_client as http_client
from service import ai_credit_collector_session_repository as session_repository
from service import ai_credit_service
from service import claude_login_account_repository as account_repository
from service import secret_cipher as cipher
from service.audit_database_executor import AuditDatabaseUnavailableError
from util.background_runner import run_in_background

logger = logging.getLogger(__name__)

COLLECT_THREAD_NAME = 'ai-credit-collect'
SCHEDULER_THREAD_NAME = 'ai-credit-collect-scheduler'
SECONDS_PER_HOUR = 60 * 60
# 주기 실행 간격의 오차 허용: 하루 주기가 6시간 점검에서 하루 더 밀리지 않게
DUE_MARGIN_SECONDS = SECONDS_PER_HOUR
# 동시에 한 번만 수집 (수동 실행과 주기 실행이 겹치면 뒤의 것은 건너뜀)
_collection_lock = threading.Lock()
# 마지막 수집이 끝난 뒤 남아 있던 브라우저 프로세스 수 (None: 아직 수집 전)
_leftover_browser_count = None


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
    """줄 목록 (Claude 는 등록 계정마다, 그 밖은 제공자마다) + 실행 중 여부"""
    statuses = {(status.provider, status.account_key): status for status in session_repository.list_session_statuses()}
    login_accounts = _list_login_accounts()
    return {
        'providers': [_to_row_response(provider_code, account_key, account_label,
                                       statuses.get((provider_code, account_key)), login_accounts)
                      for provider_code in config.COLLECTOR_COOKIE_DOMAINS
                      for account_key, account_label in _list_row_keys(provider_code, statuses, login_accounts)],
        # 로그인에 쓸 계정을 처음 고를 때의 선택지 (이름만)
        'login_accounts': [{'id': account_id, 'label': label} for account_id, label in login_accounts.items()],
        'is_running': _collection_lock.locked(),
        'leftover_browser_count': _leftover_browser_count,
        'is_secret_configured': config.is_session_secret_configured(),
        'interval_hours': config.COLLECT_INTERVAL_SECONDS // SECONDS_PER_HOUR,
    }


def _list_login_accounts() -> dict:
    """사용 중인 로그인 계정 id > 이름 (저장소를 못 읽으면 빈 목록)"""
    try:
        return {account.id: account.display_name
                for account in account_repository.list_accounts(is_enabled_only=True)}
    except account_repository.AccountStoreUnavailableError as error:
        logger.warning('[ai credit collect] login accounts unavailable : %s', error)
        return {}


def _list_row_keys(provider_code: str, statuses: dict, login_accounts: dict) -> list:
    """(계정 키, 계정 이름) 목록: 계정별 제공자는 로그인 계정 > 계정 없이 올린 세션 > 둘 다 없으면 빈 줄 1개"""
    rows = []
    if provider_code == config.ROW_PER_ACCOUNT_PROVIDER:
        rows = list(login_accounts.items())
    if (provider_code, session_repository.NO_ACCOUNT_KEY) in statuses or not rows:
        rows.append((session_repository.NO_ACCOUNT_KEY, ''))
    return rows


def _find_login_account_id(provider_code: str, account_key: int, status, login_accounts: dict):
    """이 줄이 로그인에 쓸 계정: 계정 줄은 그 계정 > 지난번에 쓴 계정 > 계정이 하나뿐이면 그것 (없으면 None)"""
    if provider_code not in config.LOGIN_PROVIDERS:
        return None
    if provider_code == config.ROW_PER_ACCOUNT_PROVIDER:
        return account_key or None
    if status is not None and status.login_account_id in login_accounts:
        return status.login_account_id
    return next(iter(login_accounts)) if len(login_accounts) == 1 else None


def collect_new_session(provider_code: str, account_key: int, login_account_id: int, storage_state: dict) -> dict:
    """새로 로그인한 세션으로 잔액을 읽은 뒤에만 저장 (실패하면 예외, 쓰던 세션 유지)"""
    provider_state = filter_storage_state(provider_code, storage_state)
    balances, refreshed_state = _read_balances(provider_code, provider_state)
    save_session(provider_code, refreshed_state, account_key)
    session_repository.set_login_account(provider_code, account_key, login_account_id)
    _record_balances(provider_code, balances, account_key)
    return _mark_result(provider_code, account_key, session_repository.STATUS_OK, has_prepaid_credit=bool(balances))


def save_session(provider_code, storage_state, account_key: int = session_repository.NO_ACCOUNT_KEY) -> dict:
    """검증 > 허용 도메인 쿠키만 남김 > 암호화 저장 > 상태 (cookie_count 포함)"""
    secret = _require_secret()
    _require_collector_provider(provider_code)
    provider_state = filter_storage_state(provider_code, storage_state)
    session_repository.save_uploaded_session(provider_code, account_key,
                                             _encrypt_storage_state(provider_state, secret), cipher.ENCRYPTION_SCHEME)
    return {'provider': provider_code, 'cookie_count': len(provider_state['cookies'])}


def delete_session(provider_code, account_key: int = session_repository.NO_ACCOUNT_KEY) -> dict:
    _require_collector_provider(provider_code)
    if not session_repository.delete_session(provider_code, account_key):
        raise CollectorSessionNotFoundError(provider_code)
    return {'provider': provider_code}


def filter_storage_state(provider_code: str, storage_state) -> dict:
    """올린 세션 > 제공자 허용 도메인 쿠키만 (다른 사이트 쿠키는 저장하지 않음, localStorage 는 쓰지 않아 버림)"""
    cookies = storage_state.get('cookies') if isinstance(storage_state, dict) else None
    if not isinstance(cookies, list):
        raise CollectorValidationError('invalid_storage_state')
    allowed_domains = config.COLLECTOR_COOKIE_DOMAINS[provider_code]
    provider_cookies = [cookie for cookie in cookies
                        if isinstance(cookie, dict) and _is_stored_cookie(provider_code, cookie, allowed_domains)]
    if not provider_cookies:
        raise CollectorValidationError('no_provider_cookies')
    provider_state = {'cookies': provider_cookies, 'origins': []}
    if len(json.dumps(provider_state)) > config.SESSION_MAX_BYTES:
        raise CollectorValidationError('storage_state_too_large')
    return provider_state


def _is_stored_cookie(provider_code: str, cookie: dict, allowed_domains) -> bool:
    """저장할 쿠키: 허용 도메인, 이름 목록이 있는 제공자는 도메인이 정확히 같고 이름이 목록에 있는 것"""
    allowed_names = config.COLLECTOR_COOKIE_NAMES.get(provider_code)
    if allowed_names is None:
        return _is_allowed_cookie_domain(cookie.get('domain'), allowed_domains)
    return cookie.get('name') in allowed_names and str(cookie.get('domain', '')).lstrip('.') in allowed_domains


def start_collection() -> bool:
    """백그라운드 수집 시작 > 시작 여부 (이미 실행 중이면 False)"""
    if _collection_lock.locked():
        return False
    run_in_background(run_collection, COLLECT_THREAD_NAME)
    return True


def run_collection(is_scheduled: bool = False) -> list:
    """저장된 세션 수집, 주기 실행은 때가 된 것만 (한 계정이 실패해도 다음 계정은 계속) > 결과 (실행 중이면 빈 목록)"""
    if not _collection_lock.acquire(blocking=False):
        return []
    # 브라우저가 필요한 세션끼리 1개를 같이 씀 (필요할 때만 열림)
    browser = browser_client.SharedBrowser()
    try:
        return [collect_session(status.provider, status.account_key, browser)
                for status in session_repository.list_session_statuses()
                if config.is_collector_provider(status.provider) and (not is_scheduled or is_due(status))]
    except AuditDatabaseUnavailableError as error:
        logger.warning('[ai credit collect] skipped : %s', error)
        return []
    finally:
        try:
            browser.close()
            _check_leftover_browsers()
        finally:
            _collection_lock.release()


def _check_leftover_browsers():
    """수집 뒤 남은 브라우저 수 기록, 0 이 아니면 경고 (진행 중인 다시 로그인의 브라우저도 셈)"""
    global _leftover_browser_count
    try:
        _leftover_browser_count = browser_client.count_browser_child_processes()
    except Exception as error:  # 확인 실패가 수집 결과에 영향을 주지 않게
        logger.warning('[ai credit collect] browser count failed : %s', type(error).__name__)
        return
    log = logger.warning if _leftover_browser_count else logger.info
    log('[ai credit collect] browsers left : %s', _leftover_browser_count)


def is_due(status) -> bool:
    """마지막 시도에서 그 제공자의 주기만큼 지났을 때"""
    if status.last_attempted_at is None:
        return True
    elapsed = datetime.now(timezone.utc) - status.last_attempted_at
    return elapsed >= timedelta(seconds=_find_interval_seconds(status.provider) - DUE_MARGIN_SECONDS)


def _find_interval_seconds(provider_code: str) -> int:
    """하루 1번, 잔액이 얼마 안 남은 제공자는 더 자주 (하루 1번 고정 제공자 제외)"""
    if provider_code not in config.DAILY_ONLY_PROVIDERS and ai_credit_service.has_balance_near_threshold(
            provider_code, config.LOW_BALANCE_WATCH_MULTIPLIER):
        return config.LOW_BALANCE_COLLECT_INTERVAL_SECONDS
    return config.COLLECT_INTERVAL_SECONDS


def _read_balances(provider_code: str, storage_state: dict, browser=None):
    """HTTP 로 읽을 수 있으면 HTTP, 아니면 브라우저 > (잔액 목록, 갱신된 세션)"""
    read_by_http = http_client.HTTP_BALANCE_READERS.get(provider_code)
    if read_by_http is not None:
        try:
            return read_by_http(storage_state)
        except http_client.HttpReadUnavailableError as error:
            logger.info('[ai credit collect] http unavailable, using browser : provider=%s %s', provider_code, error)
    return browser_client.collect_balances(provider_code, storage_state, browser)


def collect_session(provider_code: str, account_key: int, browser=None) -> dict:
    """세션 복호화 > 브라우저로 읽기 > 갱신된 세션 저장 > 장부 반영 > 결과 기록 (실패도 상태로 남김)"""
    try:
        secret = _require_secret()
        stored_session = session_repository.find_session(provider_code, account_key)
        if stored_session is None:
            raise CollectorSessionNotFoundError(provider_code)
        storage_state = json.loads(cipher.decrypt_secret_text(
            stored_session.encrypted_storage_state, stored_session.encryption_scheme, secret))
        balances, refreshed_state = _read_balances(provider_code, storage_state, browser)
        _save_refreshed_session(provider_code, account_key, refreshed_state, secret)
        recorded_count = _record_balances(provider_code, balances, account_key)
    except browser_client.CollectorLoginRequiredError:
        return _mark_result(provider_code, account_key, session_repository.STATUS_LOGIN_REQUIRED, 'session expired')
    except Exception as error:  # 수집 1건 실패가 다른 계정·주기 실행을 막지 않게 기록만
        return _mark_result(provider_code, account_key, session_repository.STATUS_FAILED, type(error).__name__)
    logger.info('[ai credit collect] ok : provider=%s account=%s recorded=%s',
                provider_code, account_key, recorded_count)
    # 조직 목록을 읽었는데 선불 조직이 없으면 '크레딧 없음'
    return _mark_result(provider_code, account_key, session_repository.STATUS_OK, has_prepaid_credit=bool(balances))


def list_logins_to_run(results: list) -> list:
    """수집 결과 > 지금 스스로 로그인할 (제공자, 로그인 계정) (만료 + 계정 정해짐 + 오늘 처음)"""
    login_accounts = _list_login_accounts()
    statuses = {(status.provider, status.account_key): status for status in session_repository.list_session_statuses()}
    logins = []
    for result in results:
        if result['status'] != session_repository.STATUS_LOGIN_REQUIRED:
            continue
        provider_code, account_key = result['provider'], result['account_key']
        login_account_id = _find_login_account_id(
            provider_code, account_key, statuses.get((provider_code, account_key)), login_accounts)
        if login_account_id and session_repository.claim_auto_login(provider_code, account_key):
            logins.append((provider_code, login_account_id))
    return logins


def _record_balances(provider_code: str, balances: list, account_key: int) -> int:
    """잔액 큰 조직부터 반영 (직접 기록하던 항목은 크레딧이 있는 조직에 연결) > 반영 건수"""
    recorded_count = 0
    for balance in sorted(balances, key=lambda item: item.remaining_amount, reverse=True):
        _require_plausible_amount(provider_code, balance)
        account = ai_credit_service.record_collected_balance(
            provider_code, balance.external_account_id, balance.account_name, balance.remaining_amount,
            balance.currency_code, can_create_account=balance.has_credit_history,
            login_account_id=account_key)
        recorded_count += 1 if account else 0
    return recorded_count


def _require_plausible_amount(provider_code: str, balance):
    """0원인데 직전 잔액이 컸으면 장부에 올리지 않고 실패"""
    limit = config.SUSPICIOUS_ZERO_PREVIOUS_AMOUNTS.get(provider_code)
    if limit is None or balance.remaining_amount != 0:
        return
    previous_amount = ai_credit_service.find_collected_amount(provider_code, balance.external_account_id)
    if previous_amount is not None and previous_amount >= limit:
        raise browser_client.CollectorBrowserError('suspicious zero balance')


def _save_refreshed_session(provider_code: str, account_key: int, refreshed_state: dict, secret: str):
    """브라우저가 갱신한 쿠키를 다시 저장 (만료 연장), 허용 도메인 쿠키가 없으면 기존 세션 유지"""
    try:
        provider_state = filter_storage_state(provider_code, refreshed_state)
    except CollectorValidationError:
        return
    session_repository.save_refreshed_session(provider_code, account_key,
                                              _encrypt_storage_state(provider_state, secret), cipher.ENCRYPTION_SCHEME)


def _mark_result(provider_code: str, account_key: int, status: str, last_error: str = '',
                 has_prepaid_credit: bool = None) -> dict:
    if status != session_repository.STATUS_OK:
        logger.warning('[ai credit collect] %s : provider=%s account=%s %s',
                       status, provider_code, account_key, last_error)
    try:
        session_repository.mark_collection_result(provider_code, account_key, status, last_error, has_prepaid_credit)
        session_repository.record_run(provider_code, account_key, status)
    except AuditDatabaseUnavailableError as error:
        logger.warning('[ai credit collect] result not saved : provider=%s %s', provider_code, error)
    return {'provider': provider_code, 'account_key': account_key, 'status': status, 'last_error': last_error}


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


def _to_row_response(provider_code: str, account_key: int, account_label: str, status,
                     login_accounts: dict) -> dict:
    """줄 상태 > API 응답 (세션 내용·메일 주소 없음)"""
    def to_iso_text(moment):
        return moment.isoformat() if moment else None
    return {
        'provider': provider_code, 'provider_label': find_provider(provider_code)['label'],
        'account_id': account_key, 'account_label': account_label,
        'login_account_id': _find_login_account_id(provider_code, account_key, status, login_accounts),
        # 로그인 계정을 고르거나 바꿀 수 있는 줄 (계정별 줄은 계정이 정해져 있음)
        'can_choose_account': provider_code != config.ROW_PER_ACCOUNT_PROVIDER and len(login_accounts) > 1,
        # 계정 줄, 또는 제공자 한 줄인데 고를 계정이 있음
        'can_log_in': provider_code in config.LOGIN_PROVIDERS and bool(login_accounts) and (
            provider_code != config.ROW_PER_ACCOUNT_PROVIDER or account_key != session_repository.NO_ACCOUNT_KEY),
        'has_session': status is not None,
        'status': status.status if status else None,
        'has_prepaid_credit': status.has_prepaid_credit if status else None,
        'last_error': status.last_error if status else '',
        'last_attempted_at': to_iso_text(status.last_attempted_at) if status else None,
        'last_collected_at': to_iso_text(status.last_collected_at) if status else None,
        'uploaded_at': to_iso_text(status.uploaded_at) if status else None,
        'login_loss_count': session_repository.count_login_losses(
            provider_code, account_key, config.LOGIN_LOSS_WINDOW_DAYS) if status else 0,
    }


def _log_in_again(results: list):
    """만료된 계정의 로그인 작업 시작 (로그인 서비스가 이 모듈을 쓰므로 여기서 늦게 불러옴)"""
    from service import ai_credit_login_service as login_service

    for provider_code, login_account_id in list_logins_to_run(results):
        login_service.start_login(provider_code, login_account_id)


def start_ai_credit_collection() -> threading.Thread:
    """데몬 스레드로 주기 수집 시작 (첫 수집은 기동 3분 뒤, 이후 6시간마다)"""
    stop_event = threading.Event()

    def run_scheduler() -> None:
        wait_seconds = config.COLLECT_FIRST_RUN_DELAY_SECONDS
        while not stop_event.wait(wait_seconds):
            wait_seconds = config.COLLECT_CHECK_INTERVAL_SECONDS
            try:
                _log_in_again(run_collection(is_scheduled=True))
            except Exception as error:  # 예외는 기록만 하고 다음 주기 계속
                logger.warning('[ai credit collect] scheduler error : %s', type(error).__name__)

    thread = threading.Thread(target=run_scheduler, daemon=True, name=SCHEDULER_THREAD_NAME)
    thread.start()
    return thread
