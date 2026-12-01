"""
AI 크레딧 디스코드 알림 설정 (#248): 점검 주기, 알림 링크, 통화 표시
받는 채널은 관리자 전용 #관제-긴급 (잔액이 팀원에게 보이지 않게 전역 alert 바인딩 사용)
"""
# 알림 조건 점검 간격 (5분): 자동 수집·직접 기록·기준 변경이 이 안에 반영됨
CHECK_INTERVAL_SECONDS = 5 * 60
# 기동 직후 관제소 런타임·첫 수집이 끝난 뒤 첫 점검 (5분)
CHECK_FIRST_RUN_DELAY_SECONDS = 5 * 60
# 알림 제목 링크
ADMIN_PAGE_URL = 'https://ai.suhsaechan.kr/api/flask/admin/ai-credit'
# 통화 코드 > 금액 앞 표시 (없으면 코드 그대로)
CURRENCY_PREFIXES = {'USD': 'US$', 'KRW': '₩'}
