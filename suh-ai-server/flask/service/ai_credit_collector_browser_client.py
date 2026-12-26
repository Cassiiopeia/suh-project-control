"""
저장된 세션 > 새 헤드리스 Chromium > 제공자별 남은 크레딧 (#237)
결제 화면이 쓰는 내부 조회 주소를 같은 페이지 안에서 호출 (공식 잔액 API 없음), 세션 키·쿠키는 로그에 남기지 않음
"""
import logging
import re
import time
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlsplit

import psutil

from config import ai_credit_collector_config as config
from service.claude_login_browser_client import BROWSER_LAUNCH_ARGS, to_regular_chrome_user_agent

logger = logging.getLogger(__name__)

# 전체 Chromium 의 새 헤드리스 모드: 헤드리스 셸은 OpenAI 재진입에서 Cloudflare 확인 화면에 막힘 (2026-11-26 실측)
NEW_HEADLESS_CHANNEL = 'chromium'
# 내부 조회 주소가 영어 응답을 주도록 고정
BROWSER_LOCALE = 'en-US'
ANTHROPIC_BILLING_URL = 'https://platform.claude.com/settings/billing'
ANTHROPIC_ORGANIZATIONS_PATH = '/api/organizations'
# 조직별 선불 크레딧: {"amount": 1234, "currency": "USD"} (amount 는 센트)
ANTHROPIC_PREPAID_CREDITS_PATH = '/api/organizations/{organization_id}/prepaid/credits'
# 선불 크레딧을 쓰는 조직의 billing_type (구독 조직 stripe_subscription 은 크레딧 조회 403)
ANTHROPIC_PREPAID_BILLING_TYPE = 'prepaid'
ANTHROPIC_KNOWN_BILLING_TYPES = (ANTHROPIC_PREPAID_BILLING_TYPE, 'stripe_subscription')
ANTHROPIC_MINOR_UNITS_PER_UNIT = 100
OPENAI_BILLING_URL = 'https://platform.openai.com/settings/organization/billing/overview'
# 재진입 때 화면이 받는 로그인 응답: user.session.sensitive_id(세션 키) + user.orgs.data(조직 목록)
OPENAI_LOGIN_RESPONSE_MARKER = '/v1/dashboard/onboarding/login'
# Google AI Studio 결제 화면: 잔액은 결제 위젯 iframe 안에 늦게 뜸 (2026-12-27 실측)
GOOGLE_BILLING_URL = 'https://aistudio.google.com/billing'
GOOGLE_LOGIN_HOST = 'accounts.google.com'
GOOGLE_PAYMENTS_FRAME_NAME = 'payments-widget-containerIframe'
# '크레딧 잔액' 바로 뒤의 원화 금액 (위의 'GCP 크레딧 잔액'은 다른 값이라 줄바꿈 앞뒤로 구분)
GOOGLE_CREDIT_BALANCE_PATTERN = re.compile(r'(?<!GCP )(?:크레딧 잔액|Credit balance)\s*₩\s*([\d,]+)')
GOOGLE_BILLING_ACCOUNT_ID_PATTERN = re.compile(r'ID:\s*([0-9A-F]{6}-[0-9A-F]{6}-[0-9A-F]{6})')
GOOGLE_CURRENCY_CODE = 'KRW'
GOOGLE_WIDGET_WAIT_SECONDS = 60
# 결제 화면 읽기에 필요한 곳만 열림: 메일·드라이브·계정 설정 등 다른 Google 서비스 요청은 모두 끊음
GOOGLE_ALLOWED_HOSTS = ('aistudio.google.com', 'payments.google.com', 'alkalimakersuite-pa.clients6.google.com',
                        'accounts.google.com', 'apis.google.com', 'www.gstatic.com', 'ssl.gstatic.com')
# 잔액 읽기에 필요 없는 큰 자원
GOOGLE_BLOCKED_RESOURCE_TYPES = ('image', 'font', 'media')
# 조직별 크레딧 요약: {"total_available": 12.34, "total_granted": 50.0}
OPENAI_CREDIT_GRANTS_URL = 'https://api.openai.com/v1/dashboard/billing/credit_grants'
OPENAI_CURRENCY_CODE = 'USD'
# 로그인 화면의 "기억된 계정" 버튼: 이름에 이메일이 들어 있음 (다른 버튼은 Continue with ...)
OPENAI_REMEMBERED_ACCOUNT_NAME_PATTERN = re.compile('@')
LOGIN_POLL_SECONDS = 1
# 하위 프로세스 이름에 이 글자가 있으면 브라우저 (chrome.exe, chrome-headless-shell, Chromium)
BROWSER_PROCESS_NAME_MARKERS = ('chrome', 'chromium', 'headless_shell')
HTTP_OK = 200
HTTP_LOGIN_REQUIRED_STATUSES = (401, 403)
# 페이지 안에서 JSON 조회 > {status, body} (본문이 JSON 이 아니면 body null)
FETCH_JSON_SCRIPT = """async ([url, headers]) => {
    const response = await fetch(url, { headers: headers || {} });
    let body = null;
    try { body = await response.json(); } catch (error) { body = null; }
    return { status: response.status, body: body };
}"""


class CollectorLoginRequiredError(Exception):
    """세션 만료 (로그인 화면으로 돌아감, 세션을 다시 올려야 함)"""


class CollectorBrowserError(Exception):
    """브라우저 실행·페이지 이동·응답 형식 실패"""


@dataclass
class CollectedBalance:
    """제공자 쪽 조직 1개의 남은 크레딧"""
    external_account_id: str
    account_name: str
    remaining_amount: Decimal
    currency_code: str
    # 크레딧을 받은 적이 있는 조직 (False 면 장부에 새 항목을 만들지 않음)
    has_credit_history: bool


class SharedBrowser:
    """수집 1회에 브라우저 1개: 처음 필요할 때 열고, close() 로 바로 닫음 (연 스레드에서만 씀)"""

    def __init__(self):
        self._playwright = None
        self._browser = None
        self._user_agent = None
        self._has_restarted = False

    def new_context(self, storage_state: dict):
        """이 세션 전용 컨텍스트 (큰 자원·분석 요청 차단, 서비스 워커가 차단을 우회하지 않게 막음)"""
        # 앞 제공자에서 브라우저가 죽었으면 1번만 새로 띄움
        if self._browser is not None and not self._browser.is_connected() and not self._has_restarted:
            self._has_restarted = True
            self.close()
        if self._browser is None:
            self._start()
        context = self._browser.new_context(storage_state=storage_state, user_agent=self._user_agent,
                                            locale=BROWSER_LOCALE, service_workers='block')
        context.route('**/*', _block_unneeded_requests)
        return context

    def _start(self):
        from playwright.sync_api import sync_playwright

        try:
            self._playwright = sync_playwright().start()
            self._browser = self._playwright.chromium.launch(headless=True, channel=NEW_HEADLESS_CHANNEL,
                                                             args=BROWSER_LAUNCH_ARGS)
            self._user_agent = to_regular_chrome_user_agent(self._browser.new_page().evaluate('navigator.userAgent'))
        except Exception:
            self.close()
            raise

    def close(self):
        """브라우저 > 드라이버 순으로 닫음, 하나가 실패해도 나머지는 닫고 예외를 올리지 않음"""
        browser, playwright = self._browser, self._playwright
        self._browser = self._playwright = None
        for close in (browser.close if browser else None, playwright.stop if playwright else None):
            if close is None:
                continue
            try:
                close()
            except Exception as error:  # 닫기 실패가 수집 잠금 해제를 막지 않게
                logger.warning('[ai credit collect] browser close failed : %s', type(error).__name__)


def count_browser_child_processes() -> int:
    """이 앱이 띄운 하위 프로세스 중 브라우저 수 (다른 프로그램의 Chrome 은 자식이 아니라 세지 않음)"""
    count = 0
    for process in psutil.Process().children(recursive=True):
        try:
            is_browser = any(marker in process.name().lower() for marker in BROWSER_PROCESS_NAME_MARKERS)
            count += 1 if is_browser and process.status() != psutil.STATUS_ZOMBIE else 0
        except psutil.Error:  # 세는 사이에 끝난 프로세스
            continue
    return count


def is_needed_request(address: str, resource_type: str) -> bool:
    host = urlsplit(address).hostname or ''
    is_analytics = any(host == suffix or host.endswith('.' + suffix) for suffix in config.BLOCKED_HOST_SUFFIXES)
    return resource_type not in config.BLOCKED_RESOURCE_TYPES and not is_analytics


def _block_unneeded_requests(route):
    if is_needed_request(route.request.url, route.request.resource_type):
        route.continue_()
    else:
        route.abort()


def collect_balances(provider_code: str, storage_state: dict, browser: SharedBrowser = None):
    """세션으로 컨텍스트 열기 > 제공자별 읽기 > (잔액 목록, 브라우저가 갱신한 세션)
    browser 를 주면 그 브라우저를 같이 쓰고 닫지 않음"""
    from playwright.sync_api import Error as PlaywrightError

    read_balances = BALANCE_READERS[provider_code]
    owned_browser = browser or SharedBrowser()
    try:
        context = owned_browser.new_context(storage_state)
        try:
            balances = read_balances(context.new_page())
            return balances, context.storage_state()
        finally:
            context.close()
    except PlaywrightError as error:
        raise CollectorBrowserError(f'browser failed: {type(error).__name__}') from error
    finally:
        if browser is None:
            owned_browser.close()


def read_anthropic_balances(page) -> list:
    """결제 화면 열기 > 조직 목록 > 선불 조직별 크레딧"""
    page.goto(ANTHROPIC_BILLING_URL, timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS, wait_until='domcontentloaded')
    page.wait_for_timeout(config.PAGE_SETTLE_MILLISECONDS)
    organizations = _fetch_json(page, ANTHROPIC_ORGANIZATIONS_PATH)
    if organizations['status'] in HTTP_LOGIN_REQUIRED_STATUSES:
        raise CollectorLoginRequiredError('anthropic session expired')
    if organizations['status'] != HTTP_OK or not isinstance(organizations['body'], list):
        raise CollectorBrowserError(f"anthropic organizations status {organizations['status']}")
    balances = []
    for organization in select_anthropic_prepaid_organizations(organizations['body']):
        credits = _fetch_json(page, ANTHROPIC_PREPAID_CREDITS_PATH.format(organization_id=organization['uuid']))
        # 선불 조직인데 못 읽으면 실패 ('크레딧 없음'으로 숨기지 않음)
        if credits['status'] != HTTP_OK:
            raise CollectorBrowserError(f"anthropic credits status {credits['status']}")
        balances.append(to_anthropic_balance(organization, credits['body']))
    return balances


def select_anthropic_prepaid_organizations(organizations: list) -> list:
    """조직 목록 > 선불 크레딧 조직만 (선불이 없는데 모르는 billing_type 이 있으면 실패)"""
    records = [organization for organization in organizations if isinstance(organization, dict)]
    prepaid = [organization for organization in records
               if organization.get('billing_type') == ANTHROPIC_PREPAID_BILLING_TYPE]
    unknown_types = sorted({str(organization.get('billing_type')) for organization in records
                            if organization.get('billing_type') not in ANTHROPIC_KNOWN_BILLING_TYPES})
    # '크레딧 없음'으로 잘못 보이지 않게
    if not prepaid and unknown_types:
        logger.warning('[ai credit collect] anthropic unknown billing type : %s', ','.join(unknown_types))
        raise CollectorBrowserError('anthropic billing type unknown')
    return prepaid


def to_anthropic_balance(organization: dict, credits: dict) -> CollectedBalance:
    """조직 + 크레딧 응답(센트) > 잔액"""
    try:
        remaining_amount = Decimal(int(credits['amount'])) / ANTHROPIC_MINOR_UNITS_PER_UNIT
        return CollectedBalance(str(organization['uuid']), str(organization.get('name') or 'Organization'),
                                remaining_amount, str(credits.get('currency') or 'USD'), True)
    except (KeyError, TypeError, ValueError) as error:
        raise CollectorBrowserError('anthropic credits format changed') from error


def read_openai_balances(page) -> list:
    """결제 화면 열기 > 기억된 계정으로 재진입 > 로그인 응답(세션 키·조직) > 조직별 크레딧"""
    login_payloads = []

    def on_response(response):
        if OPENAI_LOGIN_RESPONSE_MARKER not in response.url:
            return
        try:
            login_payloads.append(response.json())
        except Exception:  # 본문을 못 읽은 응답은 건너뜀 (다음 응답 대기)
            pass

    page.on('response', on_response)
    page.goto(OPENAI_BILLING_URL, timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS, wait_until='domcontentloaded')
    _wait_for_openai_login(page, login_payloads)
    session_key, organizations = parse_openai_login_payload(login_payloads[-1])
    balances = []
    for organization in organizations:
        credit_grants = _fetch_json(page, OPENAI_CREDIT_GRANTS_URL, {
            'authorization': 'Bearer ' + session_key, 'openai-organization': organization['id']})
        if credit_grants['status'] != HTTP_OK:
            logger.warning('[ai credit collect] openai credits skipped : status %s', credit_grants['status'])
            continue
        balances.append(to_openai_balance(organization, credit_grants['body']))
    # 조직은 있는데 하나도 못 읽으면 실패
    if organizations and not balances:
        raise CollectorBrowserError('openai credit grants unavailable')
    return balances


def _wait_for_openai_login(page, login_payloads: list):
    """로그인 응답이 올 때까지 대기, 로그인 화면이면 기억된 계정 버튼 1회 클릭 (응답 없으면 세션 만료)"""
    remembered_account_button = page.get_by_role('button', name=OPENAI_REMEMBERED_ACCOUNT_NAME_PATTERN)
    has_clicked_account = False
    deadline = time.monotonic() + config.OPENAI_LOGIN_WAIT_SECONDS
    while time.monotonic() < deadline and not login_payloads:
        if not has_clicked_account and remembered_account_button.count():
            remembered_account_button.first.click()
            has_clicked_account = True
        page.wait_for_timeout(LOGIN_POLL_SECONDS * 1000)
    if not login_payloads:
        raise CollectorLoginRequiredError('openai session expired')


def parse_openai_login_payload(login_payload: dict):
    """로그인 응답 > (세션 키, 조직 목록 [{id, title}])"""
    try:
        user = login_payload['user']
        session_key = user['session']['sensitive_id']
        organizations = [{'id': str(organization['id']), 'title': str(organization.get('title') or 'Organization')}
                         for organization in user['orgs']['data']]
    except (KeyError, TypeError) as error:
        raise CollectorBrowserError('openai login response format changed') from error
    if not session_key:
        raise CollectorLoginRequiredError('openai session key missing')
    return session_key, organizations


def to_openai_balance(organization: dict, credit_grants: dict) -> CollectedBalance:
    """조직 + 크레딧 요약 > 잔액 (받은 크레딧이 0 이면 크레딧 이력 없는 조직)"""
    try:
        remaining_amount = Decimal(str(credit_grants['total_available']))
        has_credit_history = Decimal(str(credit_grants['total_granted'])) > 0
    except (KeyError, TypeError, ArithmeticError) as error:
        raise CollectorBrowserError('openai credit grants format changed') from error
    return CollectedBalance(organization['id'], organization['title'], remaining_amount,
                            OPENAI_CURRENCY_CODE, has_credit_history)


def read_google_balances(page) -> list:
    """결제 화면 열기 > 결제 위젯의 '크레딧 잔액' 원화 금액 (못 읽거나 원화가 아니면 실패)"""
    page.context.route('**/*', _allow_only_billing_requests)
    page.goto(GOOGLE_BILLING_URL, timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS, wait_until='domcontentloaded')
    deadline = time.monotonic() + GOOGLE_WIDGET_WAIT_SECONDS
    while time.monotonic() < deadline:
        if urlsplit(page.url).hostname == GOOGLE_LOGIN_HOST:
            raise CollectorLoginRequiredError('google session expired')
        frame = page.frame(name=GOOGLE_PAYMENTS_FRAME_NAME)
        remaining_amount = parse_google_credit_balance(_read_body_text(frame))
        if remaining_amount is not None:
            account_id = GOOGLE_BILLING_ACCOUNT_ID_PATTERN.search(_read_body_text(page.main_frame))
            if account_id is None:
                raise CollectorBrowserError('google billing account id not found')
            return [CollectedBalance(account_id.group(1), 'Google AI Studio', remaining_amount,
                                     GOOGLE_CURRENCY_CODE, True)]
        page.wait_for_timeout(LOGIN_POLL_SECONDS * 1000)
    raise CollectorBrowserError('google credit balance not found')


def is_allowed_google_request(address: str, resource_type: str) -> bool:
    return urlsplit(address).hostname in GOOGLE_ALLOWED_HOSTS and resource_type not in GOOGLE_BLOCKED_RESOURCE_TYPES


def _allow_only_billing_requests(route):
    if is_allowed_google_request(route.request.url, route.request.resource_type):
        route.continue_()
    else:
        route.abort()


def parse_google_credit_balance(widget_text: str):
    """위젯 글 > 원화 잔액 (없으면 None)"""
    found = GOOGLE_CREDIT_BALANCE_PATTERN.search(widget_text)
    return Decimal(found.group(1).replace(',', '')) if found else None


def _read_body_text(frame) -> str:
    """프레임 글 (아직 없거나 다시 그려지는 중이면 빈 글)"""
    from playwright.sync_api import Error as PlaywrightError

    if frame is None:
        return ''
    try:
        return frame.inner_text('body', timeout=LOGIN_POLL_SECONDS * 1000)
    except PlaywrightError:
        return ''


def _fetch_json(page, url: str, headers: dict = None) -> dict:
    return page.evaluate(FETCH_JSON_SCRIPT, [url, headers])


# 장부 제공자 코드 > 읽기 함수 (config.COLLECTOR_COOKIE_DOMAINS 와 같은 키)
BALANCE_READERS = {
    'anthropic': read_anthropic_balances,
    'openai': read_openai_balances,
    'google_ai_studio': read_google_balances,
}
