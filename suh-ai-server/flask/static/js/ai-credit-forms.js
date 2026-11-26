/* AI 크레딧 장부 입력 창 (#236): 항목 추가·수정 창, 잔액 기록 창
   저장 성공 > 창 닫기 > 장부 다시 조회 (ai-credit-common.js loadLedger) */
(function () {
  const page = window.aiCreditPage;
  const el = page.getElement;
  const escapeHtml = window.escapeHtml;

  // 수정 중인 항목 id (추가면 null)
  let editingAccountId = null;
  // 잔액 기록 중인 항목
  let recordingAccount = null;

  function showFormError(errorElementId, errorCode) {
    el(errorElementId).textContent = page.describeError(errorCode);
    el(errorElementId).hidden = false;
  }

  /* ---------- 1. 항목 추가 · 수정 창 ---------- */
  function fillSelectOptions(selectElement, options) {
    selectElement.innerHTML = options.map(function (option) {
      return '<option value="' + escapeHtml(option.value) + '">' + escapeHtml(option.label) + '</option>';
    }).join('');
  }

  function openAccountModal(account) {
    const ledger = page.getLedger();
    editingAccountId = account ? account.id : null;
    fillSelectOptions(el('account-provider'), ledger.providers.map(function (provider) {
      return { value: provider.code, label: provider.label };
    }));
    fillSelectOptions(el('account-currency-code'), ledger.currency_codes.map(function (currencyCode) {
      return { value: currencyCode, label: currencyCode };
    }));
    el('account-modal-title').textContent = account ? '항목 수정' : '항목 추가';
    el('account-provider').value = account ? account.provider : ledger.providers[0].code;
    el('account-display-name').value = account ? account.display_name : '';
    el('account-billing-page-url').value = account ? account.billing_page_url : '';
    el('account-currency-code').value = account ? account.currency_code : ledger.currency_codes[0];
    // 이력 금액에 통화가 없어 추가한 뒤에는 수정 불가
    el('account-currency-code').disabled = Boolean(account);
    el('account-threshold-amount').value = account && account.low_balance_threshold_amount !== null
      ? account.low_balance_threshold_amount : '';
    el('account-memo').value = account ? account.memo : '';
    el('account-form-error').hidden = true;
    if (!account) applyProviderDefaults();
    el('account-modal').showModal();
  }

  // 추가할 때만: 제공자를 고르면 표시 이름·결제 화면 주소 기본값 채움 (직접 고친 값은 유지, 기본 주소 없는 제공자는 이름도 비움)
  function applyProviderDefaults() {
    if (editingAccountId !== null) return;
    const providers = page.getLedger().providers;
    const provider = providers.find(function (item) { return item.code === el('account-provider').value; });
    if (!provider) return;
    const defaultNames = providers.map(function (item) { return item.label; });
    const defaultUrls = providers.map(function (item) { return item.default_billing_page_url; });
    const nameInput = el('account-display-name');
    const urlInput = el('account-billing-page-url');
    if (!nameInput.value || defaultNames.includes(nameInput.value)) nameInput.value = provider.default_billing_page_url ? provider.label : '';
    if (!urlInput.value || defaultUrls.includes(urlInput.value)) urlInput.value = provider.default_billing_page_url;
  }

  function buildAccountRequestBody() {
    const thresholdText = el('account-threshold-amount').value.trim();
    const body = {
      provider: el('account-provider').value,
      display_name: el('account-display-name').value,
      billing_page_url: el('account-billing-page-url').value,
      // 빈 값이면 경고 기준 해제
      low_balance_threshold_amount: thresholdText === '' ? null : thresholdText,
      memo: el('account-memo').value,
    };
    if (editingAccountId === null) body.currency_code = el('account-currency-code').value;
    return body;
  }

  async function onAccountFormSubmitted(event) {
    event.preventDefault();
    el('account-submit').disabled = true;
    try {
      const isCreating = editingAccountId === null;
      const response = await apiFetch(isCreating ? page.API : page.API + '/' + editingAccountId, {
        method: isCreating ? 'POST' : 'PUT', body: JSON.stringify(buildAccountRequestBody()),
      });
      const responseBody = await page.readResponseBody(response);
      if (!response.ok) { showFormError('account-form-error', responseBody.error); return; }
      el('account-modal').close();
      showToast((isCreating ? '항목 추가됨: ' : '항목 수정됨: ') + escapeHtml(responseBody.display_name), 'success');
      await page.loadLedger();
    } finally {
      el('account-submit').disabled = false;
    }
  }

  /* ---------- 2. 잔액 기록 창 ---------- */
  function openBalanceModal(account) {
    recordingAccount = account;
    el('balance-modal-title').textContent = account.display_name + ' 잔액 기록';
    el('balance-current-amount').textContent = page.formatAmount(account.remaining_amount, account.currency_code);
    el('balance-amount-label').textContent = '남은 금액 (' + account.currency_code + ')';
    el('balance-billing-link').hidden = !account.billing_page_url;
    if (account.billing_page_url) el('balance-billing-link').href = account.billing_page_url;
    el('balance-remaining-amount').value = '';
    el('balance-memo').value = '';
    el('balance-form-error').hidden = true;
    el('balance-modal').showModal();
    el('balance-remaining-amount').focus();
  }

  async function onBalanceFormSubmitted(event) {
    event.preventDefault();
    el('balance-submit').disabled = true;
    try {
      const response = await apiFetch(page.API + '/' + recordingAccount.id + '/balance', {
        method: 'POST',
        body: JSON.stringify({ remaining_amount: el('balance-remaining-amount').value, memo: el('balance-memo').value }),
      });
      const responseBody = await page.readResponseBody(response);
      if (!response.ok) { showFormError('balance-form-error', responseBody.error); return; }
      el('balance-modal').close();
      const account = responseBody.account;
      // 전후 값 표시 (첫 기록이면 새 값만)
      const previousAmount = responseBody.previous_amount === null ? ''
        : page.formatAmount(responseBody.previous_amount, account.currency_code) + ' > ';
      showToast(escapeHtml(account.display_name) + ' 잔액 기록됨: ' +
        escapeHtml(previousAmount + page.formatAmount(account.remaining_amount, account.currency_code)), 'success');
      await page.loadLedger();
    } finally {
      el('balance-submit').disabled = false;
    }
  }

  /* ---------- 3. 카드 버튼 (잔액 기록 · 수정) ---------- */
  function onAccountCardClicked(event) {
    const cardAction = page.readCardAction(event);
    if (!cardAction) return;
    if (cardAction.action === 'record') openBalanceModal(cardAction.account);
    if (cardAction.action === 'edit') openAccountModal(cardAction.account);
  }

  /* ---------- 4. 시작 ---------- */
  document.addEventListener('DOMContentLoaded', function () {
    el('account-add').addEventListener('click', function () { openAccountModal(null); });
    el('account-cancel').addEventListener('click', function () { el('account-modal').close(); });
    el('account-provider').addEventListener('change', applyProviderDefaults);
    el('account-form').addEventListener('submit', onAccountFormSubmitted);
    el('balance-cancel').addEventListener('click', function () { el('balance-modal').close(); });
    el('balance-form').addEventListener('submit', onBalanceFormSubmitted);
    el('account-cards').addEventListener('click', onAccountCardClicked);
  });
})();
