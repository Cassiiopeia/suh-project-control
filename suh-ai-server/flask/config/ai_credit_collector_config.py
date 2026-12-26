"""
AI 크레딧 자동 수집 설정 (#237): 수집 대상 제공자와 세션 쿠키 허용 도메인, 수집 주기, 브라우저 대기 시간
세션: 한 번 로그인한 브라우저의 쿠키 묶음(Playwright storage state), 암호화해서 관제소 DB 에 보관
"""
import os

from config import claude_login_config

# 수집 대상: 장부 제공자 코드(config/ai_credit_config.py PROVIDERS) > 세션에 남길 쿠키 도메인 (그 외 도메인 쿠키는 저장 전 제거)
COLLECTOR_COOKIE_DOMAINS = {
    'anthropic': ('claude.com', 'claude.ai', 'anthropic.com'),
    'openai': ('openai.com', 'chatgpt.com'),
    'google_ai_studio': ('google.com',),
}
# 쿠키를 이름까지 좁히는 제공자: 도메인이 정확히 같고 이름이 목록에 있는 것만 저장
# google: 2026-12-27 실측, 이 4개만으로 결제 화면이 열림 (계정 전체 권한이라 더 넓히지 않음)
COLLECTOR_COOKIE_NAMES = {
    'google_ai_studio': ('SID', 'SAPISID', '__Secure-1PSID', '__Secure-1PSIDTS'),
}
# 때가 된 세션이 있는지 점검하는 간격 (6시간)
COLLECT_CHECK_INTERVAL_SECONDS = 6 * 60 * 60
# 평소 수집 간격 (하루 1번)
COLLECT_INTERVAL_SECONDS = 24 * 60 * 60
# 잔액이 경고 기준의 몇 배 아래인 제공자는 더 자주 읽음
LOW_BALANCE_COLLECT_INTERVAL_SECONDS = 6 * 60 * 60
LOW_BALANCE_WATCH_MULTIPLIER = 2
# 잔액과 상관없이 하루 1번만 읽는 제공자 (google: 자주 읽으면 로그인이 풀리기 쉬움)
DAILY_ONLY_PROVIDERS = ('google_ai_studio',)
# 브라우저 없이 읽을 때의 요청 이름·제한 시간
HTTP_USER_AGENT = 'suh-ai-credit-collector/1.0'
HTTP_TIMEOUT_SECONDS = 30
# 브라우저 수집에서 받지 않는 자원 (잔액 읽기에 필요 없음)
BLOCKED_RESOURCE_TYPES = ('image', 'font', 'media')
BLOCKED_HOST_SUFFIXES = ('google-analytics.com', 'googletagmanager.com', 'segment.io', 'segment.com',
                         'datadoghq.com', 'sentry.io', 'statsigapi.net', 'intercom.io')
# 0원으로 읽혔는데 직전 잔액이 이 값 이상이면 잘못 읽은 것으로 봄 (장부 통화 기준)
SUSPICIOUS_ZERO_PREVIOUS_AMOUNTS = {'google_ai_studio': 5000}
# 최근 며칠 동안 로그인이 이 횟수를 넘게 풀리면 알림
LOGIN_LOSS_WINDOW_DAYS = 7
LOGIN_LOSS_ALERT_COUNT = 2
# 기동 직후 다른 폴러와 겹치지 않게 첫 수집을 미루는 시간 (3분)
COLLECT_FIRST_RUN_DELAY_SECONDS = 3 * 60
# 올릴 수 있는 세션 JSON 최대 크기 (512KB)
SESSION_MAX_BYTES = 512 * 1024
# 페이지 이동 제한 시간 (밀리초)
PAGE_GOTO_TIMEOUT_MILLISECONDS = 45000
# 페이지 이동 뒤 화면 스크립트가 자리 잡기를 기다리는 시간 (밀리초)
PAGE_SETTLE_MILLISECONDS = 5000
# OpenAI 재진입(기억된 계정 버튼 > 로그인 응답) 최대 대기 (초)
OPENAI_LOGIN_WAIT_SECONDS = 45

# 로그인 계정마다 한 줄인 제공자 (그 밖은 제공자마다 한 줄)
ROW_PER_ACCOUNT_PROVIDER = 'anthropic'
# 서버가 메일로 스스로 로그인할 수 있는 제공자 (anthropic: 메일 링크, openai: 메일 일회용 코드)
LOGIN_PROVIDERS = ('anthropic', 'openai')
OPENAI_LOGIN_URL = 'https://platform.openai.com/login'
ANTHROPIC_LOGIN_URL = 'https://platform.claude.com/login'
# 로그인 메일을 기다리는 최대 시간 (초)
LOGIN_MAIL_WAIT_SECONDS = 180
LOGIN_MAIL_POLL_SECONDS = 5
# 서버와 메일 서버의 시계 차이 허용 (초)
LOGIN_MAIL_CLOCK_SKEW_SECONDS = 30
# 링크를 연 뒤 콘솔 화면이 뜨기를 기다리는 시간 (밀리초)
LOGIN_COMPLETE_TIMEOUT_MILLISECONDS = 60000

# .env: 세션 암호화 비밀 문구 (없으면 Claude 로그인 계정 비밀 문구 CLAUDE_LOGIN_ACCOUNT_SECRET 를 같이 씀)
ENV_SESSION_SECRET = 'AI_CREDIT_SESSION_SECRET'


def get_session_secret():
    return os.environ.get(ENV_SESSION_SECRET) or claude_login_config.get_account_secret()


def is_session_secret_configured() -> bool:
    return bool(get_session_secret())


def is_collector_provider(provider_code) -> bool:
    return provider_code in COLLECTOR_COOKIE_DOMAINS
