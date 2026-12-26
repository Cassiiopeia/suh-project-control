"""
AI 크레딧 장부 (#236): 입력 검증, 항목 추가·수정·삭제, 잔액 기록, 낮은 잔액·오래된 기록 판정, 통화별 합계
제공자에 잔액 조회 API 가 없어 결제 화면에서 본 값을 사람이 기록 > 금액은 Decimal, 응답은 문자열
자동 수집 반영 (#237): 수집기가 읽은 조직별 잔액을 항목에 연결해 기록
"""
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from config import ai_credit_config as config
from service import ai_credit_repository as repository
from service import claude_login_account_repository as login_account_repository

DISPLAY_NAME_MAX_LENGTH = 100
BILLING_PAGE_URL_MAX_LENGTH = 500
ACCOUNT_MEMO_MAX_LENGTH = 500
BALANCE_MEMO_MAX_LENGTH = 200
# 결제 화면 주소는 화면에서 링크로 열림 > 웹 주소만 허용
BILLING_PAGE_URL_PREFIXES = ('https://', 'http://')
# 자동 수집이 남기는 이력 메모
COLLECTED_BALANCE_MEMO = '자동 수집'
# 자동 수집으로 만든 항목 이름: {제공자 이름} · {조직 이름}, 겹치면 조직 id 끝 6자리를 붙임
COLLECTED_ACCOUNT_NAME_SEPARATOR = ' · '
EXTERNAL_ID_SUFFIX_LENGTH = 6
# 금액 범위: NUMERIC(14, 2) 저장 한도 (소수 2자리로 반올림)
AMOUNT_UNIT = Decimal('0.01')
AMOUNT_MAX = Decimal('999999999999.99')


class AiCreditValidationError(Exception):
    """입력 형식 오류 (reason: 화면 문구 키)"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class AiCreditAccountNotFoundError(Exception):
    """항목 id 없음"""


def current_time() -> datetime:
    return datetime.now(timezone.utc)


def describe_ledger() -> dict:
    """항목 목록 + 통화별 합계 + 화면 선택지(제공자·통화·오래됨 기준)"""
    accounts = repository.list_accounts()
    login_labels = _find_login_labels()
    return {
        'accounts': [to_account_response(account, login_labels) for account in accounts],
        'totals': _summarize_totals_by_currency(accounts),
        'providers': [dict(provider) for provider in config.PROVIDERS],
        'currency_codes': list(config.CURRENCY_CODES),
        'stale_after_days': config.STALE_AFTER_DAYS,
    }


def _find_login_labels() -> dict:
    """로그인 계정 id > 이름 (계정 저장소를 못 읽으면 이름 없이 표시)"""
    try:
        return {account.id: account.display_name for account in login_account_repository.list_accounts()}
    except login_account_repository.AccountStoreUnavailableError:
        return {}


def create_account(body: dict) -> dict:
    """검증 > 저장 > 응답 (잔액은 비어 있음, 잔액 기록으로 채움)"""
    account_id = repository.insert_account(
        provider=_normalize_provider(body.get('provider')),
        display_name=_normalize_display_name(body.get('display_name')),
        billing_page_url=_normalize_billing_page_url(body.get('billing_page_url')),
        currency_code=_normalize_currency_code(body.get('currency_code')),
        low_balance_threshold_amount=_normalize_threshold_amount(body.get('low_balance_threshold_amount')),
        memo=_normalize_memo(body.get('memo'), ACCOUNT_MEMO_MAX_LENGTH))
    return to_account_response(repository.find_account(account_id))


def update_account(account_id: int, body: dict) -> dict:
    """전달된 항목만 수정 (경고 기준은 null 로 해제, 통화는 수정 불가)"""
    _require_account(account_id)
    normalizers = {
        'provider': _normalize_provider,
        'display_name': _normalize_display_name,
        'billing_page_url': _normalize_billing_page_url,
        'low_balance_threshold_amount': _normalize_threshold_amount,
        'memo': lambda memo: _normalize_memo(memo, ACCOUNT_MEMO_MAX_LENGTH),
    }
    fields = {name: normalize(body[name]) for name, normalize in normalizers.items() if name in body}
    repository.update_account(account_id, fields)
    return to_account_response(_require_account(account_id))


def delete_account(account_id: int) -> dict:
    account = _require_account(account_id)
    repository.delete_account(account_id)
    return to_account_response(account)


def record_balance(account_id: int, remaining_amount, memo) -> dict:
    """검증 > 잔액·확인 시각 갱신 + 이력 추가 > 항목 + 이전 금액"""
    amount = _normalize_amount(remaining_amount, 'invalid_amount')
    balance_memo = _normalize_memo(memo, BALANCE_MEMO_MAX_LENGTH)
    balance_record = repository.record_balance(account_id, amount, balance_memo)
    if balance_record is None:
        raise AiCreditAccountNotFoundError(f'account not found: {account_id}')
    return {'account': to_account_response(_require_account(account_id)),
            'previous_amount': _to_amount_text(balance_record.previous_amount)}


def record_collected_balance(provider: str, external_account_id: str, account_name: str,
                             remaining_amount: Decimal, currency_code: str, can_create_account: bool,
                             login_account_id: int = 0):
    """자동 수집 1건 반영: 연결 항목 찾기·연결·추가 > 금액이 바뀌면 이력 추가, 같으면 확인 시각만
    연결 항목이 없고 can_create_account 가 False 면 건너뜀 (None)"""
    amount = remaining_amount.quantize(AMOUNT_UNIT, rounding=ROUND_HALF_UP)
    account = _resolve_collected_account(provider, external_account_id, account_name, currency_code,
                                         can_create_account)
    if account is None:
        return None
    if login_account_id:
        repository.set_login_account(account.id, login_account_id)
    if account.remaining_amount is not None and account.remaining_amount == amount:
        repository.touch_balance_checked(account.id)
    else:
        repository.record_balance(account.id, amount, COLLECTED_BALANCE_MEMO)
    return to_account_response(_require_account(account.id))


def has_balance_near_threshold(provider: str, multiplier: int) -> bool:
    """이 제공자 항목 중 잔액이 경고 기준의 multiplier 배 아래인 것이 있음"""
    return any(account.provider == provider and account.remaining_amount is not None
               and account.low_balance_threshold_amount is not None
               and account.remaining_amount <= account.low_balance_threshold_amount * multiplier
               for account in repository.list_accounts())


def find_collected_amount(provider: str, external_account_id: str):
    """자동 수집이 이어 쓸 항목의 지금 잔액 (없으면 None)"""
    account = repository.find_account_by_external_id(provider, external_account_id)
    if account is None:
        unlinked_accounts = repository.list_unlinked_accounts(provider)
        account = _find_linkable_account(unlinked_accounts, external_account_id)
    return account.remaining_amount if account else None


def _find_linkable_account(unlinked_accounts: list, external_account_id: str):
    """직접 기록하던 항목 중 이 조직 것: 결제 화면 주소에 id 가 있는 것 > 하나뿐이면 그것"""
    for account in unlinked_accounts:
        if external_account_id in (account.billing_page_url or ''):
            return account
    return unlinked_accounts[0] if len(unlinked_accounts) == 1 else None


def _resolve_collected_account(provider, external_account_id, account_name, currency_code, can_create_account):
    """연결된 항목 > 없으면 미연결 항목이 1개일 때 그 항목을 연결 > 그것도 아니면 새 항목 추가"""
    account = repository.find_account_by_external_id(provider, external_account_id)
    if account is not None:
        return account
    if not can_create_account:
        return None
    linkable_account = _find_linkable_account(repository.list_unlinked_accounts(provider), external_account_id)
    if linkable_account is not None:
        repository.link_external_account(linkable_account.id, external_account_id)
        return linkable_account
    return _require_account(_insert_collected_account(provider, external_account_id, account_name, currency_code))


def _insert_collected_account(provider, external_account_id, account_name, currency_code) -> int:
    provider_config = config.find_provider(provider)
    fields = {'provider': provider, 'billing_page_url': provider_config['default_billing_page_url'],
              'currency_code': _normalize_currency_code(currency_code), 'low_balance_threshold_amount': None,
              'memo': '', 'external_account_id': external_account_id}
    display_name = (provider_config['label'] + COLLECTED_ACCOUNT_NAME_SEPARATOR + account_name)
    try:
        return repository.insert_account(display_name=display_name[:DISPLAY_NAME_MAX_LENGTH], **fields)
    except repository.DuplicateAiCreditAccountError:
        # 같은 이름의 조직이 둘 (예: OpenAI Personal 2개) > 조직 id 끝자리로 구분
        suffix = f' ({external_account_id[-EXTERNAL_ID_SUFFIX_LENGTH:]})'
        return repository.insert_account(
            display_name=display_name[:DISPLAY_NAME_MAX_LENGTH - len(suffix)] + suffix, **fields)


def list_balance_history(account_id: int) -> list:
    _require_account(account_id)
    return [to_balance_record_response(balance_record)
            for balance_record in repository.list_balance_history(account_id, config.BALANCE_HISTORY_LIMIT)]


def to_account_response(account, login_labels: dict = None) -> dict:
    """항목 > API 응답 (판정 2개 포함)"""
    provider = config.find_provider(account.provider)
    return {
        'id': account.id, 'provider': account.provider,
        'provider_label': provider['label'] if provider else account.provider,
        'display_name': account.display_name, 'billing_page_url': account.billing_page_url,
        'currency_code': account.currency_code,
        'remaining_amount': _to_amount_text(account.remaining_amount),
        'low_balance_threshold_amount': _to_amount_text(account.low_balance_threshold_amount),
        'memo': account.memo,
        'balance_checked_at': account.balance_checked_at.isoformat() if account.balance_checked_at else None,
        'is_low_balance': _is_low_balance(account),
        'is_stale': _is_stale(account),
        # 자동 수집 대상 조직과 연결된 항목
        'is_auto_collected': account.external_account_id is not None,
        'login_account_label': (login_labels or {}).get(account.login_account_id, ''),
    }


def to_balance_record_response(balance_record) -> dict:
    """이력 > API 응답 (change_amount: 새 값 - 이전 값, 첫 기록은 None)"""
    has_previous_amount = balance_record.previous_amount is not None
    change_amount = balance_record.remaining_amount - balance_record.previous_amount if has_previous_amount else None
    return {
        'id': balance_record.id,
        'previous_amount': _to_amount_text(balance_record.previous_amount),
        'remaining_amount': _to_amount_text(balance_record.remaining_amount),
        'change_amount': _to_amount_text(change_amount),
        'memo': balance_record.memo,
        'recorded_at': balance_record.recorded_at.isoformat(),
    }


def _is_low_balance(account) -> bool:
    """남은 금액이 경고 기준 이하 (잔액·기준 둘 다 있을 때만)"""
    if account.remaining_amount is None or account.low_balance_threshold_amount is None:
        return False
    return account.remaining_amount <= account.low_balance_threshold_amount


def _is_stale(account) -> bool:
    """마지막 확인 후 STALE_AFTER_DAYS 경과 (기록 없는 항목은 화면에서 '기록 없음'으로 따로 표시)"""
    if account.balance_checked_at is None:
        return False
    return current_time() - account.balance_checked_at > timedelta(days=config.STALE_AFTER_DAYS)


def _summarize_totals_by_currency(accounts) -> list:
    """잔액 기록이 있는 항목만 통화별 합계 (환율 환산 없음)"""
    totals = {}
    for account in accounts:
        if account.remaining_amount is None:
            continue
        total = totals.setdefault(account.currency_code, {'total_amount': Decimal('0'), 'account_count': 0})
        total['total_amount'] += account.remaining_amount
        total['account_count'] += 1
    return [{'currency_code': currency_code, 'total_amount': _to_amount_text(total['total_amount']),
             'account_count': total['account_count']} for currency_code, total in sorted(totals.items())]


def _require_account(account_id: int):
    account = repository.find_account(account_id)
    if account is None:
        raise AiCreditAccountNotFoundError(f'account not found: {account_id}')
    return account


def _to_amount_text(amount):
    return None if amount is None else str(amount.quantize(AMOUNT_UNIT))


def _normalize_provider(provider) -> str:
    if not isinstance(provider, str) or config.find_provider(provider) is None:
        raise AiCreditValidationError('invalid_provider')
    return provider


def _normalize_display_name(display_name) -> str:
    name = display_name.strip() if isinstance(display_name, str) else ''
    if not name or len(name) > DISPLAY_NAME_MAX_LENGTH:
        raise AiCreditValidationError('invalid_display_name')
    return name


def _normalize_billing_page_url(billing_page_url) -> str:
    """빈 값 허용 (결제 화면 링크 없음)"""
    if billing_page_url is None:
        return ''
    url = billing_page_url.strip() if isinstance(billing_page_url, str) else None
    is_web_url = bool(url) and url.lower().startswith(BILLING_PAGE_URL_PREFIXES)
    if url is None or len(url) > BILLING_PAGE_URL_MAX_LENGTH or (url and not is_web_url):
        raise AiCreditValidationError('invalid_billing_page_url')
    return url


def _normalize_currency_code(currency_code) -> str:
    """빈 값이면 기본 통화"""
    if currency_code is None or currency_code == '':
        return config.CURRENCY_CODES[0]
    code = currency_code.strip().upper() if isinstance(currency_code, str) else ''
    if code not in config.CURRENCY_CODES:
        raise AiCreditValidationError('invalid_currency_code')
    return code


def _normalize_threshold_amount(threshold_amount):
    """빈 값·null 이면 경고 기준 없음"""
    if threshold_amount is None or threshold_amount == '':
        return None
    return _normalize_amount(threshold_amount, 'invalid_threshold_amount')


def _normalize_amount(amount, invalid_reason: str) -> Decimal:
    """숫자·숫자 문자열 > 소수 2자리 Decimal (0 이상, 저장 한도 이하)"""
    # bool 은 int 의 하위 타입이라 먼저 거름
    if isinstance(amount, bool) or not isinstance(amount, (int, float, str)):
        raise AiCreditValidationError(invalid_reason)
    try:
        parsed_amount = Decimal(str(amount).strip().replace(',', ''))
    except InvalidOperation as error:
        raise AiCreditValidationError(invalid_reason) from error
    if not parsed_amount.is_finite() or parsed_amount < 0 or parsed_amount > AMOUNT_MAX:
        raise AiCreditValidationError(invalid_reason)
    return parsed_amount.quantize(AMOUNT_UNIT, rounding=ROUND_HALF_UP)


def _normalize_memo(memo, max_length: int) -> str:
    if memo is None:
        return ''
    text = memo.strip() if isinstance(memo, str) else None
    if text is None or len(text) > max_length:
        raise AiCreditValidationError('invalid_memo')
    return text
