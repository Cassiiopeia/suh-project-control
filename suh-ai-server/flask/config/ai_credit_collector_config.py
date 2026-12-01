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
}
# 자동 수집 간격 (6시간)
COLLECT_INTERVAL_SECONDS = 6 * 60 * 60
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

# .env: 세션 암호화 비밀 문구 (없으면 Claude 로그인 계정 비밀 문구 CLAUDE_LOGIN_ACCOUNT_SECRET 를 같이 씀)
ENV_SESSION_SECRET = 'AI_CREDIT_SESSION_SECRET'


def get_session_secret():
    return os.environ.get(ENV_SESSION_SECRET) or claude_login_config.get_account_secret()


def is_session_secret_configured() -> bool:
    return bool(get_session_secret())


def is_collector_provider(provider_code) -> bool:
    return provider_code in COLLECTOR_COOKIE_DOMAINS
