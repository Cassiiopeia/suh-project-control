"""
Claude Console 메일 링크 로그인: 새 헤드리스 Chromium 1개에서 주소 입력 > 링크 열기 > 세션
링크 요청과 열기를 같은 브라우저에서 함, 주소·링크·쿠키는 로그에 남기지 않음
"""
from config import ai_credit_collector_config as config
from service.ai_credit_collector_browser_client import BROWSER_LOCALE, NEW_HEADLESS_CHANNEL
from service.claude_login_browser_client import BROWSER_LAUNCH_ARGS, to_regular_chrome_user_agent

EMAIL_INPUT_SELECTOR = 'input[type="email"]'


class LoginPageBlockedError(Exception):
    """로그인 화면에 주소 칸이 없음 (봇 확인 화면, 화면 변경)"""


class LoginNotCompletedError(Exception):
    """링크를 열었지만 콘솔로 들어가지 않음"""


class LoginBrowserError(Exception):
    """브라우저 실행·페이지 이동 실패"""


def log_in_with_mail_link(email_address: str, wait_for_link) -> dict:
    """로그인 화면 > 주소 제출 > wait_for_link() 가 준 링크 열기 > 세션(storage state)"""
    from playwright.sync_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeout, sync_playwright

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, channel=NEW_HEADLESS_CHANNEL,
                                                 args=BROWSER_LAUNCH_ARGS)
            try:
                user_agent = to_regular_chrome_user_agent(browser.new_page().evaluate('navigator.userAgent'))
                context = browser.new_context(user_agent=user_agent, locale=BROWSER_LOCALE)
                page = context.new_page()
                page.goto(config.ANTHROPIC_LOGIN_URL, timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS,
                          wait_until='domcontentloaded')
                try:
                    page.fill(EMAIL_INPUT_SELECTOR, email_address,
                              timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS)
                except PlaywrightTimeout as error:
                    raise LoginPageBlockedError('email input not found') from error
                page.press(EMAIL_INPUT_SELECTOR, 'Enter')
                magic_link = wait_for_link()
                page.goto(magic_link, timeout=config.PAGE_GOTO_TIMEOUT_MILLISECONDS, wait_until='domcontentloaded')
                try:
                    page.wait_for_url(_is_console_address, timeout=config.LOGIN_COMPLETE_TIMEOUT_MILLISECONDS)
                except PlaywrightTimeout as error:
                    raise LoginNotCompletedError('console not reached') from error
                page.wait_for_timeout(config.PAGE_SETTLE_MILLISECONDS)
                return context.storage_state()
            finally:
                browser.close()
    except PlaywrightError as error:
        raise LoginBrowserError(f'browser failed: {type(error).__name__}') from error


def _is_console_address(address: str) -> bool:
    """로그인·링크 화면을 벗어남"""
    path = address.split('#')[0].split('?')[0]
    return '/magic-link' not in path and '/login' not in path
