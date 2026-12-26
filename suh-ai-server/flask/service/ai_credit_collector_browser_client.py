"""
저장된 세션 > 새 헤드리스 Chromium > 제공자별 남은 크레딧 (#237)
결제 화면이 쓰는 내부 조회 주소를 같은 페이지 안에서 호출 (공식 잔액 API 없음), 세션 키·쿠키는 로그에 남기지 않음
"""
import logging
import re
import time
from dataclasses import dataclass
from decimal import Decimal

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
ANTHROPIC_MINOR_UNITS_PER_UNIT = 100
OPENAI_BILLING_URL = 'https://platform.openai.com/settings/organization/billing/overview'
# 재진입 때 화면이 받는 로그인 응답: user.session.sensitive_id(세션 키) + user.orgs.data(조직 목록)
OPENAI_LOGIN_RESPONSE_MARKER = '/v1/dashboard/onboarding/login'
# 조직별 크레딧 요약: {"total_available": 12.34, "total_granted": 50.0}
OPENAI_CREDIT_GRANTS_URL = 'https://api.openai.com/v1/dashboard/billing/credit_grants'
OPENAI_CURRENCY_CODE = 'USD'
# 로그인 화면의 "기억된 계정" 버튼: 이름에 이메일이 들어 있음 (다른 버튼은 Continue with ...)
OPENAI_REMEMBERED_ACCOUNT_NAME_PATTERN = re.compile('@')
LOGIN_POLL_SECONDS = 1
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


def collect_balances(provider_code: str, storage_state: dict):
    """세션으로 브라우저 열기 > 제공자별 읽기 > (잔액 목록, 브라우저가 갱신한 세션)"""
    from playwright.sync_api import Error as PlaywrightError, sync_playwright

    read_balances = BALANCE_READERS[provider_code]
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, channel=NEW_HEADLESS_CHANNEL,
                                                 args=BROWSER_LAUNCH_ARGS)
            try:
                user_agent = to_regular_chrome_user_agent(browser.new_page().evaluate('navigator.userAgent'))
                context = browser.new_context(storage_state=storage_state, user_agent=user_agent,
                                              locale=BROWSER_LOCALE)
                balances = read_balances(context.new_page())
                return balances, context.storage_state()
            finally:
                browser.close()
    except PlaywrightError as error:
        raise CollectorBrowserError(f'browser failed: {type(error).__name__}') from error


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
    """조직 목록 > 선불 크레딧 조직만"""
    return [organization for organization in organizations
            if isinstance(organization, dict) and organization.get('billing_type') == ANTHROPIC_PREPAID_BILLING_TYPE]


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


def _fetch_json(page, url: str, headers: dict = None) -> dict:
    return page.evaluate(FETCH_JSON_SCRIPT, [url, headers])


# 장부 제공자 코드 > 읽기 함수 (config.COLLECTOR_COOKIE_DOMAINS 와 같은 키)
BALANCE_READERS = {
    'anthropic': read_anthropic_balances,
    'openai': read_openai_balances,
}
