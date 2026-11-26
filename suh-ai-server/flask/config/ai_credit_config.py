"""
AI 크레딧 장부 설정 (#236): 제공자 목록, 통화 목록, 오래된 기록 기준, 이력 조회 건수
화면은 이 값을 API 응답(providers, currency_codes, stale_after_days)으로만 받아 씀
"""

# 제공자: code 저장값, label 화면 이름, default_billing_page_url 항목 추가 창 기본 주소
# 앞 3개는 migrations/0006 기본 항목과 같은 값 (test_ai_credit_service 가 일치 검사)
PROVIDERS = (
    {'code': 'google_ai_studio', 'label': 'Google AI Studio',
     'default_billing_page_url': 'https://aistudio.google.com/usage?tab=billing'},
    {'code': 'openai', 'label': 'OpenAI Platform',
     'default_billing_page_url': 'https://platform.openai.com/settings/organization/billing/overview'},
    {'code': 'anthropic', 'label': 'Claude Console',
     'default_billing_page_url': 'https://platform.claude.com/settings/billing'},
    {'code': 'other', 'label': '기타', 'default_billing_page_url': ''},
)
# 통화 코드 (ISO 4217), 첫 값이 기본
CURRENCY_CODES = ('USD', 'KRW', 'EUR', 'JPY')
# 마지막 확인 후 이 일수가 지나면 "확인 필요" 표시
STALE_AFTER_DAYS = 7
# 항목별 이력 조회 최대 건수
BALANCE_HISTORY_LIMIT = 50


def find_provider(provider_code):
    """제공자 코드 > 제공자 설정 (없으면 None)"""
    return next((provider for provider in PROVIDERS if provider['code'] == provider_code), None)
