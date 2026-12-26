"""
제공자 콘솔 메일 로그인: 새 헤드리스 Chromium 1개에서 주소 입력 > 메일로 온 링크·코드 > 세션
요청과 확인을 같은 브라우저에서 함, 주소·링크·코드·쿠키는 로그에 남기지 않음
"""
import re
from urllib.parse import urlsplit

from config import ai_credit_collector_config as config
from service.ai_credit_collector_browser_client import BROWSER_LOCALE, NEW_HEADLESS_CHANNEL
from service.claude_login_browser_client import BROWSER_LAUNCH_ARGS, to_regular_chrome_user_agent

EMAIL_INPUT_SELECTOR = 'input[type="email"], input[name="email"]'
CODE_INPUT_SELECTOR = 'input[autocomplete="one-time-code"], input[name="code"], input[inputmode="numeric"]'
# 비밀번호 화면의 일회용 코드 단추 (화면 언어는 en-US 고정)
ONE_TIME_CODE_BUTTON_PATTERN = re.compile('one-time code', re.IGNORECASE)
OPENAI_PLATFORM_HOST = 'platform.openai.com'


class LoginPageBlockedError(Exception):
    """로그인 화면에 주소 칸·코드 단추가 없음 (봇 확인 화면, 화면 변경)"""


class LoginNotCompletedError(Exception):
    """링크·코드를 넣었지만 콘솔로 들어가지 않음 (추가 확인 요구 포함)"""


class LoginBrowserError(Exception):
    """브라우저 실행·페이지 이동 실패"""


def log_in_with_mail_link(email_address: str, wait_for_link) -> dict:
    """Claude Console: 주소 제출 > wait_for_link() 가 준 링크 열기 > 세션(storage state)"""
    def open_mail_link(page):
        _submit_address(page, config.ANTHROPIC_LOGIN_URL, email_address)
        page.goto(wait_for_link(), timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS, wait_until='domcontentloaded')
        _wait_until_logged_in(page, _is_console_address)

    return _log_in_with_new_browser(open_mail_link)


def log_in_with_mail_code(email_address: str, wait_for_code) -> dict:
    """OpenAI: 주소 제출 > 일회용 코드 요청 > wait_for_code() 가 준 코드 입력 > 세션(storage state)"""
    def enter_mail_code(page):
        _submit_address(page, config.OPENAI_LOGIN_URL, email_address)
        _require_element(lambda: page.get_by_role('button', name=ONE_TIME_CODE_BUTTON_PATTERN).click(
            timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS), 'one-time code button not found')
        code = wait_for_code()
        _require_element(lambda: page.locator(CODE_INPUT_SELECTOR).first.fill(
            code, timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS), 'code input not found')
        page.keyboard.press('Enter')
        _wait_until_logged_in(page, _is_openai_platform_address)

    return _log_in_with_new_browser(enter_mail_code)


def _log_in_with_new_browser(log_in) -> dict:
    """새 브라우저 > log_in(page) > 세션, 브라우저는 성공·실패 공통으로 닫음"""
    from playwright.sync_api import Error as PlaywrightError, sync_playwright

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, channel=NEW_HEADLESS_CHANNEL,
                                                 args=BROWSER_LAUNCH_ARGS)
            try:
                user_agent = to_regular_chrome_user_agent(browser.new_page().evaluate('navigator.userAgent'))
                context = browser.new_context(user_agent=user_agent, locale=BROWSER_LOCALE)
                page = context.new_page()
                log_in(page)
                page.wait_for_timeout(config.PAGE_SETTLE_MILLISECONDS)
                return context.storage_state()
            finally:
                browser.close()
    except PlaywrightError as error:
        raise LoginBrowserError(f'browser failed: {type(error).__name__}') from error


def _submit_address(page, login_url: str, email_address: str):
    page.goto(login_url, timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS, wait_until='domcontentloaded')
    _require_element(lambda: page.locator(EMAIL_INPUT_SELECTOR).first.fill(
        email_address, timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS), 'email input not found')
    page.locator(EMAIL_INPUT_SELECTOR).first.press('Enter')


def _require_element(act, missing_reason: str):
    """화면 요소가 끝내 없으면 '막힘'으로 알림"""
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    try:
        act()
    except PlaywrightTimeout as error:
        raise LoginPageBlockedError(missing_reason) from error


def _wait_until_logged_in(page, is_logged_in_address):
    from playwright.sync_api import TimeoutError as PlaywrightTimeout

    try:
        page.wait_for_url(is_logged_in_address, timeout=config.LOGIN_COMPLETE_TIMEOUT_MILLISECONDS)
    except PlaywrightTimeout as error:
        raise LoginNotCompletedError('console not reached') from error


def _is_openai_platform_address(address: str) -> bool:
    """인증 화면(auth.openai.com)을 벗어나 콘솔로 들어옴"""
    return urlsplit(address).hostname == OPENAI_PLATFORM_HOST


def _is_console_address(address: str) -> bool:
    """로그인·링크 화면을 벗어남"""
    path = address.split('#')[0].split('?')[0]
    return '/magic-link' not in path and '/login' not in path
