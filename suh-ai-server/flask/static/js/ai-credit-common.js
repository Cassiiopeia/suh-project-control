/* AI 크레딧 장부 공통 (#236): 장부 조회·보관, 금액·시각 표시, 실패 문구
   사용처: ai-credit.js, ai-credit-forms.js (이 파일을 먼저 로드). API: ../ai-credit/accounts */
window.aiCreditPage = (function () {
  const API = '../ai-credit/accounts';
  // 장부를 다시 읽은 뒤 알림 (카드·요약 다시 그리기)
  const LEDGER_LOADED_EVENT = 'ai-credit:ledger-loaded';
  // 서버 error 코드 > 화면 문구
  const ERROR_LABELS = {
    invalid_provider: '제공자를 목록에서 골라 주세요.',
    invalid_display_name: '표시 이름을 1~100자로 입력하세요.',
    invalid_billing_page_url: '결제 화면 주소는 https:// 로 시작하는 500자 이내 주소여야 합니다.',
    invalid_currency_code: '통화를 목록에서 골라 주세요.',
    invalid_amount: '남은 금액은 0 이상의 숫자로 입력하세요.',
    invalid_threshold_amount: '경고 기준 금액은 0 이상의 숫자로 입력하세요.',
    invalid_memo: '메모가 너무 깁니다.',
    duplicate_account: '같은 표시 이름의 항목이 이미 있습니다.',
    account_not_found: '항목을 찾지 못했습니다. 목록을 새로 고칩니다.',
    store_unavailable: '장부 DB에 접속하지 못했습니다.',
    invalid_storage_state: '세션 JSON 형식이 아닙니다. {"cookies": [...]} 모양이어야 합니다.',
    no_provider_cookies: '이 서비스의 로그인 쿠키가 세션에 없습니다. 로그인된 브라우저에서 다시 내보내세요.',
    storage_state_too_large: '세션이 너무 큽니다.',
    secret_not_configured: '서버에 세션 암호화 비밀 문구가 없습니다.',
    session_not_found: '올려 둔 세션이 없습니다.',
  };
  const DATE_TIME_FORMAT = new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
  });
  const MINUTE_MILLISECONDS = 60 * 1000;
  const HOUR_MILLISECONDS = 60 * MINUTE_MILLISECONDS;
  const DAY_MILLISECONDS = 24 * HOUR_MILLISECONDS;

  // 서버 응답 그대로 (accounts, totals, providers, currency_codes, stale_after_days)
  let ledger = { accounts: [], totals: [], providers: [], currency_codes: [], stale_after_days: 0 };

  function getElement(id) { return document.getElementById(id); }

  function getLedger() { return ledger; }

  function findAccount(accountId) {
    return ledger.accounts.find(function (account) { return account.id === accountId; });
  }

  // JSON 이 아니거나 비어 있으면 빈 객체 (실패 응답도 문구를 만들 수 있게)
  async function readResponseBody(response) {
    try { return await response.json(); } catch (error) { return {}; }
  }

  // 실패 문구 + 에러 코드
  function describeError(errorCode) {
    return (ERROR_LABELS[errorCode] || '요청에 실패했습니다.') + (errorCode ? ' [' + errorCode + ']' : '');
  }

  /* 장부 조회 > 보관 > LEDGER_LOADED_EVENT (실패 시 DB 안내 표시, 이전 값 유지) */
  async function loadLedger() {
    try {
      const response = await apiFetch(API + '?t=' + Date.now());
      const responseBody = await readResponseBody(response);
      getElement('store-warning').hidden = response.ok || responseBody.error !== 'store_unavailable';
      if (!response.ok) { showToast(describeError(responseBody.error), 'error'); return; }
      ledger = responseBody;
      document.dispatchEvent(new CustomEvent(LEDGER_LOADED_EVENT));
    } catch (error) {
      console.warn('ai credit ledger failed:', error);
    }
  }

  // 금액 문자열 + 통화 코드 > 화면 표시 ($12.50, ₩10,000), null 이면 '-'
  function formatAmount(amountText, currencyCode) {
    if (amountText === null || amountText === undefined) return '-';
    return new Intl.NumberFormat('ko-KR', {
      style: 'currency', currency: currencyCode, currencyDisplay: 'narrowSymbol',
    }).format(Number(amountText));
  }

  function formatDateTime(isoText) {
    return DATE_TIME_FORMAT.format(new Date(isoText));
  }

  // 지난 시간 > 방금 / N분 전 / N시간 전 / N일 전
  function formatElapsedTime(isoText) {
    const elapsedMilliseconds = Date.now() - new Date(isoText).getTime();
    if (elapsedMilliseconds < MINUTE_MILLISECONDS) return '방금';
    if (elapsedMilliseconds < HOUR_MILLISECONDS) return Math.floor(elapsedMilliseconds / MINUTE_MILLISECONDS) + '분 전';
    if (elapsedMilliseconds < DAY_MILLISECONDS) return Math.floor(elapsedMilliseconds / HOUR_MILLISECONDS) + '시간 전';
    return Math.floor(elapsedMilliseconds / DAY_MILLISECONDS) + '일 전';
  }

  // 카드 버튼 클릭 > { action, account } (버튼이 아니거나 항목이 없으면 null)
  function readCardAction(event) {
    const control = event.target.closest('[data-action]');
    const card = control && control.closest('[data-account-id]');
    const account = card && findAccount(Number(card.dataset.accountId));
    return account ? { action: control.dataset.action, account: account } : null;
  }

  return {
    API: API, LEDGER_LOADED_EVENT: LEDGER_LOADED_EVENT,
    getElement: getElement, getLedger: getLedger, findAccount: findAccount, loadLedger: loadLedger,
    readResponseBody: readResponseBody, describeError: describeError, readCardAction: readCardAction,
    formatAmount: formatAmount, formatDateTime: formatDateTime, formatElapsedTime: formatElapsedTime,
  };
})();
