/* AI 크레딧 장부 화면 (#236). base: /admin/ai-credit
   흐름: 장부 조회 > 요약(통화별 합계·낮은 잔액·확인 필요) + 항목 카드 > 카드 버튼(이력 · 삭제)
   추가·수정·잔액 기록 창은 ai-credit-forms.js */
(function () {
  const page = window.aiCreditPage;
  const el = page.getElement;
  const escapeHtml = window.escapeHtml;

  /* ---------- 1. 요약 ---------- */
  function renderSummary() {
    const ledger = page.getLedger();
    const lowBalanceCount = ledger.accounts.filter(function (account) { return account.is_low_balance; }).length;
    const staleCount = ledger.accounts.filter(function (account) { return account.is_stale; }).length;
    const totalStats = ledger.totals.map(function (total) {
      return renderStat('남은 크레딧 합계 (' + escapeHtml(total.currency_code) + ')',
        escapeHtml(page.formatAmount(total.total_amount, total.currency_code)), total.account_count + '개 항목', 'wallet', '');
    });
    if (!totalStats.length) totalStats.push(renderStat('남은 크레딧 합계', '-', '기록된 잔액 없음', 'wallet', ''));
    el('credit-summary').innerHTML = totalStats.join('') +
      renderStat('낮은 잔액', lowBalanceCount + '개', '경고 기준 이하', 'triangle-alert', lowBalanceCount ? 'text-error' : '') +
      renderStat('확인 필요', staleCount + '개', ledger.stale_after_days + '일 넘게 확인 안 함', 'clock', staleCount ? 'text-warning' : '');
    el('stale-rule').textContent = '마지막 확인 후 ' + ledger.stale_after_days + '일이 지나면 "확인 필요"로 표시합니다.';
  }

  function renderStat(title, valueHtml, description, iconName, valueClass) {
    return '<div class="stat">' +
      '<div class="stat-figure opacity-60"><i data-lucide="' + iconName + '" class="size-7"></i></div>' +
      '<div class="stat-title">' + title + '</div>' +
      '<div class="stat-value text-2xl font-mono ' + valueClass + '">' + valueHtml + '</div>' +
      '<div class="stat-desc">' + description + '</div></div>';
  }

  /* ---------- 2. 항목 카드 ---------- */
  function renderAccounts() {
    const accounts = page.getLedger().accounts;
    el('account-cards').innerHTML = accounts.map(renderAccountCard).join('');
    el('account-cards').hidden = !accounts.length;
    el('no-accounts').hidden = Boolean(accounts.length);
    if (window.lucide) lucide.createIcons();
  }

  function renderAccountCard(account) {
    const hasBalance = account.remaining_amount !== null;
    const badges = [
      account.is_low_balance ? '<span class="badge badge-error badge-sm gap-1"><i data-lucide="triangle-alert" class="size-3"></i>낮은 잔액</span>' : '',
      account.is_stale ? '<span class="badge badge-warning badge-sm gap-1"><i data-lucide="clock" class="size-3"></i>확인 필요</span>' : '',
      hasBalance ? '' : '<span class="badge badge-ghost badge-sm">기록 없음</span>',
      account.is_auto_collected ? '<span class="badge badge-info badge-sm gap-1"><i data-lucide="bot" class="size-3"></i>자동 수집</span>' : '',
    ].join('');
    const checkedLine = account.balance_checked_at
      ? escapeHtml(page.formatDateTime(account.balance_checked_at)) + ' 확인 (' + escapeHtml(page.formatElapsedTime(account.balance_checked_at)) + ')'
      : '아직 잔액을 기록하지 않았습니다';
    const thresholdLine = account.low_balance_threshold_amount !== null
      ? '<span>경고 기준 ' + escapeHtml(page.formatAmount(account.low_balance_threshold_amount, account.currency_code)) + ' 이하</span>' : '';
    const billingLink = account.billing_page_url
      ? '<a class="btn btn-outline btn-sm" href="' + escapeHtml(account.billing_page_url) + '" target="_blank" rel="noopener noreferrer">' +
        '<i data-lucide="external-link" class="size-4"></i>결제 화면</a>' : '';
    return '<div class="card bg-base-100 shadow border border-base-300" data-account-id="' + account.id + '">' +
      '<div class="card-body gap-3">' +
        '<div class="min-w-0"><div class="text-xs opacity-70 break-words">' +
            escapeHtml([account.provider_label, account.login_account_label].filter(Boolean).join(' · ')) + '</div>' +
          '<h2 class="font-bold break-words">' + escapeHtml(account.display_name) + '</h2></div>' +
        (badges ? '<div class="flex flex-wrap gap-1">' + badges + '</div>' : '') +
        '<div class="font-mono text-3xl font-bold ' + (account.is_low_balance ? 'text-error' : '') + '">' +
          escapeHtml(page.formatAmount(account.remaining_amount, account.currency_code)) + '</div>' +
        '<div class="text-xs opacity-70 flex flex-wrap gap-x-3 gap-y-1"><span>' + checkedLine + '</span>' + thresholdLine + '</div>' +
        (account.memo ? '<p class="text-sm opacity-80 break-words">' + escapeHtml(account.memo) + '</p>' : '') +
        '<div class="card-actions items-center justify-between mt-1">' +
          '<div class="flex gap-2">' + billingLink +
            '<button class="btn btn-sm ' + (account.is_auto_collected ? 'btn-outline' : 'btn-primary') + '" data-action="record"><i data-lucide="pencil-line" class="size-4"></i>' +
              (account.is_stale && !account.is_auto_collected ? '금액 적기' : '잔액 기록') + '</button></div>' +
          '<div class="flex">' +
            '<button class="btn btn-ghost btn-xs" data-action="history"><i data-lucide="history" class="size-3"></i>이력</button>' +
            '<button class="btn btn-ghost btn-xs" data-action="edit"><i data-lucide="pencil" class="size-3"></i>수정</button>' +
            '<button class="btn btn-ghost btn-xs text-error" data-action="delete" aria-label="삭제"><i data-lucide="trash-2" class="size-3"></i></button>' +
          '</div>' +
        '</div>' +
      '</div></div>';
  }

  /* ---------- 3. 카드 버튼 (이력 · 삭제) ---------- */
  async function onAccountCardClicked(event) {
    const cardAction = page.readCardAction(event);
    if (!cardAction) return;
    if (cardAction.action === 'history') await openHistoryModal(cardAction.account);
    if (cardAction.action === 'delete') await deleteAccount(cardAction.account);
  }

  async function openHistoryModal(account) {
    el('history-modal-title').textContent = account.display_name + ' 변경 이력';
    el('history-rows').innerHTML = '<tr><td colspan="4" class="opacity-60">불러오는 중</td></tr>';
    el('history-modal').showModal();
    const response = await apiFetch(page.API + '/' + account.id + '/history?t=' + Date.now());
    const responseBody = await page.readResponseBody(response);
    if (!response.ok) {
      el('history-rows').innerHTML = '<tr><td colspan="4" class="text-error">' + escapeHtml(page.describeError(responseBody.error)) + '</td></tr>';
      return;
    }
    const history = responseBody.history || [];
    el('history-rows').innerHTML = history.length
      ? history.map(function (balanceRecord) { return renderHistoryRow(balanceRecord, account.currency_code); }).join('')
      : '<tr><td colspan="4" class="opacity-60">아직 기록이 없습니다.</td></tr>';
  }

  function renderHistoryRow(balanceRecord, currencyCode) {
    return '<tr>' +
      '<td class="text-xs whitespace-nowrap">' + escapeHtml(page.formatDateTime(balanceRecord.recorded_at)) + '</td>' +
      '<td class="text-right font-mono">' + escapeHtml(page.formatAmount(balanceRecord.remaining_amount, currencyCode)) + '</td>' +
      '<td class="text-right font-mono text-xs">' + renderChangeAmount(balanceRecord.change_amount, currencyCode) + '</td>' +
      '<td class="text-xs break-words">' + escapeHtml(balanceRecord.memo) + '</td></tr>';
  }

  // change_amount: 줄면 빨강, 늘면 초록(+), 0 이면 변동 없음, 첫 기록은 null
  function renderChangeAmount(changeAmountText, currencyCode) {
    if (changeAmountText === null) return '<span class="opacity-60">첫 기록</span>';
    const changeAmount = Number(changeAmountText);
    if (changeAmount === 0) return '<span class="opacity-60">변동 없음</span>';
    const formattedAmount = escapeHtml(page.formatAmount(changeAmountText, currencyCode));
    return changeAmount > 0 ? '<span class="text-success">+' + formattedAmount + '</span>'
      : '<span class="text-error">' + formattedAmount + '</span>';
  }

  // 삭제 확인 창 > 확인이면 true (취소·바깥 클릭·Esc 는 false)
  function confirmDelete(account) {
    const modal = el('delete-modal');
    el('delete-account-name').textContent = account.display_name;
    modal.returnValue = '';
    return new Promise(function (resolve) {
      modal.addEventListener('close', function () { resolve(modal.returnValue === 'accept'); }, { once: true });
      modal.showModal();
      el('delete-cancel').focus();  // 실수로 Enter 를 눌러도 취소
    });
  }

  async function deleteAccount(account) {
    if (!await confirmDelete(account)) return;
    const response = await apiFetch(page.API + '/' + account.id, { method: 'DELETE' });
    if (response.ok) showToast('항목 삭제됨: ' + escapeHtml(account.display_name), 'success');
    else showToast(page.describeError((await page.readResponseBody(response)).error), 'error');
    await page.loadLedger();
  }

  /* ---------- 4. 시작 ---------- */
  document.addEventListener('DOMContentLoaded', function () {
    document.addEventListener(page.LEDGER_LOADED_EVENT, function () { renderSummary(); renderAccounts(); });
    el('account-cards').addEventListener('click', onAccountCardClicked);
    el('ledger-refresh').addEventListener('click', page.loadLedger);
    page.loadLedger();
  });
})();
