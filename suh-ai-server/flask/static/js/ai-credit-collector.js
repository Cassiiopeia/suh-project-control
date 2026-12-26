/* AI 크레딧 자동 수집 카드 (#237, #335). API: ../ai-credit/collector
   흐름: 상태 조회 > 계정별 줄(상태 · 마지막 수집 · 로그인한 날 · 다시 로그인) > 지금 수집·로그인(끝날 때까지 상태 다시 조회 > 장부 새로 고침) */
(function () {
  const page = window.aiCreditPage;
  const el = page.getElement;
  const escapeHtml = window.escapeHtml;
  const API = '../ai-credit/collector';
  // 수집·로그인 중 상태 다시 조회 간격 (밀리초)
  const RUNNING_POLL_MILLISECONDS = 3000;
  // status 코드 > 배지 (never 아직 수집 전, ok 정상, login_required 세션 만료, failed 그 외 실패)
  const STATUS_BADGES = {
    never: { label: '수집 대기', badgeClass: 'badge-ghost', icon: 'clock' },
    ok: { label: '정상', badgeClass: 'badge-success', icon: 'check' },
    login_required: { label: '다시 로그인 필요', badgeClass: 'badge-warning', icon: 'log-in' },
    failed: { label: '수집 실패', badgeClass: 'badge-error', icon: 'triangle-alert' },
  };
  const NO_SESSION_BADGE = { label: '로그인 필요', badgeClass: 'badge-warning', icon: 'log-in' };
  const GOOGLE_LOGIN_BADGE = { label: '구글 로그인 필요', badgeClass: 'badge-warning', icon: 'log-in' };
  // 선불 크레딧 조직이 없는 계정 (구독만)
  const NO_CREDIT_BADGE = { label: '크레딧 없음', badgeClass: 'badge-ghost', icon: 'circle-off' };
  // 로그인 단계 코드 > 화면 문구 (순서대로)
  const LOGIN_STEPS = { opening: '로그인 화면 여는 중', waiting_mail: '메일 기다리는 중', logging_in: '로그인 중', reading: '잔액 읽는 중' };
  // 실패 사유 코드 > 무엇 때문이고 무엇을 누르면 되는지
  const LOGIN_FAILURES = {
    mail_timeout: '로그인 메일이 오지 않았어요. 잠시 뒤 "다시 로그인"을 눌러 주세요.',
    mail_error: '메일함에 들어가지 못했어요. Claude 로그인 화면에서 이 계정의 접속 테스트를 눌러 확인해 주세요.',
    page_blocked: '로그인 화면이 열리지 않았어요. 잠시 뒤 다시 누르고, 계속되면 ⋯ 메뉴의 "직접 올리기"를 써 주세요.',
    not_completed: '메일로 받은 링크·코드를 넣었지만 로그인되지 않았어요. 한 번 더 눌러 보고, 휴대폰·패스키 확인을 요구하는 계정이면 ⋯ 메뉴의 "직접 올리기"를 써 주세요.',
    browser_error: '서버 브라우저가 멈췄어요. 잠시 뒤 "다시 로그인"을 눌러 주세요.',
    secret_error: '저장해 둔 앱 비밀번호를 읽지 못했어요. Claude 로그인 화면에서 이 계정을 다시 저장해 주세요.',
    read_failed: '로그인은 됐지만 잔액을 못 읽었어요. 잠시 뒤 "다시 로그인"을 눌러 주세요.',
    unexpected: '로그인하지 못했어요. 잠시 뒤 "다시 로그인"을 눌러 주세요.',
  };

  // 좁은 화면: 행 > 2칸 격자(서비스·상태 / 마지막 수집 / 로그인한 날 / 버튼), 머리글 숨김은 ai_credit.html (#246)
  const PROVIDER_ROW_CLASS = 'max-sm:grid max-sm:grid-cols-[1fr_auto_auto] max-sm:items-center max-sm:border-b max-sm:border-base-300 max-sm:py-1 max-sm:[&>td]:border-0';
  const MOMENT_CELL_CLASS = 'text-xs max-sm:col-span-3 max-sm:py-0.5';
  // 좁은 화면 버튼 자리: 주 버튼이 있으면 아랫줄 전체, ⋯ 만 있으면 상태 옆
  const WIDE_ACTION_CELL_CLASS = 'max-sm:col-span-3';
  const MENU_ONLY_CELL_CLASS = 'max-sm:row-start-1 max-sm:col-start-3 max-sm:pl-0';

  let collector = { providers: [], is_running: false, is_secret_configured: true, interval_hours: 0 };
  // 세션을 올리는 중인 줄
  let uploadingRow = null;
  // 로그인 계정을 고르는 중인 줄
  let choosingRow = null;
  let runningPollTimer = null;

  /* ---------- 1. 상태 ---------- */
  async function loadCollector() {
    try {
      const response = await apiFetch(API + '?t=' + Date.now());
      const responseBody = await page.readResponseBody(response);
      if (!response.ok) {
        el('collector-rows').innerHTML = '<tr><td colspan="5" class="opacity-60">' + escapeHtml(page.describeError(responseBody.error)) + '</td></tr>';
        return;
      }
      const hasJustFinished = isBusy(collector) && !isBusy(responseBody);
      collector = responseBody;
      renderCollector();
      scheduleRunningPoll();
      // 수집·로그인이 방금 끝남 > 장부 카드·요약 갱신
      if (hasJustFinished) await page.loadLedger();
    } catch (error) {
      console.warn('ai credit collector failed:', error);
    }
  }

  function renderCollector() {
    el('collector-interval').textContent = collector.interval_hours;
    el('collector-secret-warning').hidden = collector.is_secret_configured !== false;
    el('collector-run').disabled = collector.is_running;
    el('collector-run-label').textContent = collector.is_running ? '수집 중' : '지금 수집';
    el('collector-rows').innerHTML = collector.providers.map(renderProviderRow).join('');
    if (window.lucide) lucide.createIcons();
  }

  function isLoggingIn(row) {
    return Boolean(row.login && LOGIN_STEPS[row.login.step]);
  }

  function isBusy(state) {
    return state.is_running || state.providers.some(isLoggingIn);
  }

  // 마지막으로 성공한 수집보다 뒤에 난 로그인 실패만 보여 줌
  function isLoginFailed(row) {
    if (!row.login || row.login.step !== 'failed') return false;
    return !row.last_collected_at || new Date(row.login.finished_at) > new Date(row.last_collected_at);
  }

  function selectBadge(row) {
    if (!row.has_session) return NO_SESSION_BADGE;
    if (row.status === 'ok' && row.has_prepaid_credit === false) return NO_CREDIT_BADGE;
    if (row.status === 'login_required' && hasLoginGuide(row)) return GOOGLE_LOGIN_BADGE;
    return STATUS_BADGES[row.status] || STATUS_BADGES.never;
  }

  // 서버가 스스로 로그인하지 않는 줄은 다시 로그인하는 법을 안내
  function hasLoginGuide(row) {
    return row.provider === 'google_ai_studio';
  }

  function renderStatus(row) {
    if (isLoggingIn(row)) {
      const stepNumber = Object.keys(LOGIN_STEPS).indexOf(row.login.step) + 1;
      return '<span class="inline-flex items-center gap-1 text-xs"><span class="loading loading-spinner loading-xs"></span>' +
        LOGIN_STEPS[row.login.step] + ' (' + stepNumber + '/' + Object.keys(LOGIN_STEPS).length + ')</span>';
    }
    const badge = selectBadge(row);
    return '<span class="badge ' + badge.badgeClass + ' badge-sm gap-1 whitespace-nowrap"><i data-lucide="' + badge.icon + '" class="size-3"></i>' + badge.label + '</span>';
  }

  // 상태 아래 한 줄: 로그인 실패 이유, 수집 실패 원인
  function renderStatusNote(row) {
    if (isLoginFailed(row)) {
      return '<div class="text-xs text-error-readable mt-1">' + escapeHtml(LOGIN_FAILURES[row.login.failure_reason] || LOGIN_FAILURES.unexpected) + '</div>';
    }
    if (row.has_session && row.status === 'failed') {
      return '<div class="text-xs opacity-60 mt-1">결제 화면을 읽지 못했어요. "지금 수집"을 눌러 주세요. [' + escapeHtml(row.last_error) + ']</div>';
    }
    if (row.login_loss_count > 0 && hasLoginGuide(row)) {
      return '<div class="text-xs opacity-60 mt-1">최근 7일 동안 로그인이 ' + Number(row.login_loss_count) + '번 풀렸어요.</div>';
    }
    return '';
  }

  function hasPrimaryButton(row) {
    const isLoginNeeded = !row.has_session || row.status === 'login_required' || isLoginFailed(row);
    return isLoginNeeded && !isLoggingIn(row);
  }

  function renderLoginButton(action, iconName, label) {
    return '<button class="btn btn-primary btn-sm" data-action="' + action + '"><i data-lucide="' + iconName + '" class="size-4"></i>' + label + '</button>';
  }

  // 로그인이 필요할 때만 주 버튼, 나머지는 ⋯ 메뉴
  function renderRowActions(row) {
    let primary = '';
    if (hasPrimaryButton(row)) {
      if (hasLoginGuide(row)) primary = renderLoginButton('login-guide', 'circle-help', '다시 로그인하는 법');
      else if (!row.can_log_in) primary = renderLoginButton('upload', 'upload', '직접 올리기');
      else primary = renderLoginButton('login', 'log-in', row.has_session ? '다시 로그인' : '로그인');
    }
    const items = [
      row.can_log_in ? '<li><button data-action="login"><i data-lucide="log-in" class="size-4"></i>다시 로그인</button></li>' : '',
      row.can_log_in && row.can_choose_account && row.login_account_id
        ? '<li><button data-action="choose-account"><i data-lucide="users" class="size-4"></i>다른 계정으로 로그인</button></li>' : '',
      '<li><button data-action="upload"><i data-lucide="upload" class="size-4"></i>직접 올리기(고급)</button></li>',
      row.has_session ? '<li><button class="text-error" data-action="delete-session"><i data-lucide="trash-2" class="size-4"></i>세션 삭제</button></li>' : '',
    ].join('');
    return '<div class="flex flex-wrap items-center justify-end gap-1">' + primary +
      '<details class="dropdown dropdown-end"><summary class="btn btn-ghost btn-sm btn-square" aria-label="더 보기"><i data-lucide="ellipsis" class="size-4"></i></summary>' +
      '<ul class="dropdown-content menu bg-base-100 rounded-box border border-base-300 shadow z-10 w-48 p-1 text-left">' + items + '</ul></details></div>';
  }

  function renderProviderRow(row, index) {
    const name = escapeHtml(row.provider_label) +
      (row.account_label ? '<div class="text-xs font-normal opacity-60">' + escapeHtml(row.account_label) + '</div>' : '');
    return '<tr class="' + PROVIDER_ROW_CLASS + '" data-row-index="' + index + '">' +
      '<td class="font-bold whitespace-nowrap">' + name + '</td>' +
      '<td class="max-sm:text-right">' + renderStatus(row) + renderStatusNote(row) + '</td>' +
      renderMomentCell('마지막 수집', row.last_collected_at) +
      renderMomentCell('로그인한 날', row.uploaded_at) +
      '<td class="text-right whitespace-nowrap ' + (hasPrimaryButton(row) ? WIDE_ACTION_CELL_CLASS : MENU_ONLY_CELL_CLASS) + '">' +
        renderRowActions(row) + '</td></tr>';
  }

  // 좁은 화면은 머리글이 없어 칸 안에 라벨 표시
  function renderMomentCell(label, isoText) {
    return '<td class="' + MOMENT_CELL_CLASS + '"><span class="sm:hidden opacity-60">' + label + ' </span>' + renderMoment(isoText) + '</td>';
  }

  function renderMoment(isoText) {
    if (!isoText) return '<span class="opacity-60">없음</span>';
    return escapeHtml(page.formatDateTime(isoText)) + ' <span class="opacity-60">(' + escapeHtml(page.formatElapsedTime(isoText)) + ')</span>';
  }

  // 수집·로그인 중일 때만 주기적으로 다시 조회 (끝나면 멈춤)
  function scheduleRunningPoll() {
    clearTimeout(runningPollTimer);
    if (isBusy(collector)) runningPollTimer = setTimeout(loadCollector, RUNNING_POLL_MILLISECONDS);
  }

  /* ---------- 2. 지금 수집 ---------- */
  async function onRunClicked() {
    el('collector-run').disabled = true;
    const response = await apiFetch(API + '/run', { method: 'POST' });
    const responseBody = await page.readResponseBody(response);
    if (!response.ok) { showToast(page.describeError(responseBody.error), 'error'); await loadCollector(); return; }
    showToast(responseBody.is_started ? '수집을 시작했습니다. 1분쯤 걸립니다.' : '이미 수집 중입니다.', 'info');
    // 백그라운드 시작 직후라 실행 중으로 표시하고 상태 조회를 이어감
    collector.is_running = true;
    renderCollector();
    scheduleRunningPoll();
  }

  /* ---------- 3. 다시 로그인 · 직접 올리기 · 삭제 ---------- */
  function findRowAction(event) {
    const control = event.target.closest('[data-action]');
    const tableRow = control && control.closest('[data-row-index]');
    const row = tableRow && collector.providers[Number(tableRow.dataset.rowIndex)];
    return row ? { action: control.dataset.action, row: row } : null;
  }

  async function onProviderRowClicked(event) {
    const rowAction = findRowAction(event);
    if (!rowAction) return;
    if (rowAction.action === 'login') {
      // 지난번 계정이 있으면 바로 시작, 없으면 처음 한 번 고름
      if (rowAction.row.login_account_id) await logInAgain(rowAction.row, rowAction.row.login_account_id);
      else openAccountModal(rowAction.row);
    }
    if (rowAction.action === 'choose-account') openAccountModal(rowAction.row);
    if (rowAction.action === 'login-guide') el('google-login-guide').showModal();
    if (rowAction.action === 'upload') openSessionModal(rowAction.row);
    if (rowAction.action === 'delete-session') await deleteSession(rowAction.row);
  }

  async function logInAgain(row, accountId) {
    const response = await apiFetch(API + '/logins/' + Number(accountId) + '?provider=' + encodeURIComponent(row.provider), { method: 'POST' });
    if (!response.ok) showToast(page.describeError((await page.readResponseBody(response)).error), 'error');
    // 시작 직후라 첫 단계를 바로 보여 주고 상태 조회를 이어감
    else row.login = { step: 'opening' };
    renderCollector();
    scheduleRunningPoll();
  }

  function openAccountModal(row) {
    choosingRow = row;
    el('account-choice-list').innerHTML = collector.login_accounts.map(function (account) {
      return '<li><button data-account-id="' + Number(account.id) + '">' + escapeHtml(account.label) + '</button></li>';
    }).join('');
    el('account-choice-modal').showModal();
  }

  async function onAccountChosen(event) {
    const control = event.target.closest('[data-account-id]');
    if (!control) return;
    el('account-choice-modal').close();
    // 목록을 다시 읽었을 수 있어 제공자로 지금 줄을 찾음
    const row = collector.providers.find(function (item) { return item.provider === choosingRow.provider; });
    if (row) await logInAgain(row, Number(control.dataset.accountId));
  }

  function buildSessionAddress(row) {
    return API + '/sessions/' + encodeURIComponent(row.provider) + '?account_id=' + Number(row.account_id);
  }

  function openSessionModal(row) {
    uploadingRow = row;
    el('session-modal-title').textContent = [row.provider_label, row.account_label, '직접 올리기'].filter(Boolean).join(' · ');
    el('session-storage-state').value = '';
    el('session-form-error').hidden = true;
    el('session-modal').showModal();
  }

  function showSessionError(message) {
    el('session-form-error').textContent = message;
    el('session-form-error').hidden = false;
  }

  async function onSessionFormSubmitted(event) {
    event.preventDefault();
    let storageState;
    try { storageState = JSON.parse(el('session-storage-state').value); } catch (error) {
      showSessionError(page.describeError('invalid_storage_state'));
      return;
    }
    el('session-submit').disabled = true;
    try {
      const response = await apiFetch(buildSessionAddress(uploadingRow), {
        method: 'PUT', body: JSON.stringify({ storage_state: storageState }),
      });
      const responseBody = await page.readResponseBody(response);
      if (!response.ok) { showSessionError(page.describeError(responseBody.error)); return; }
      el('session-modal').close();
      showToast('세션 저장됨 (쿠키 ' + Number(responseBody.cookie_count) + '개). 지금 수집을 눌러 확인하세요.', 'success');
      await loadCollector();
    } finally {
      // 세션 원문은 성공·실패 공통으로 지움
      if (!el('session-modal').open) el('session-storage-state').value = '';
      el('session-submit').disabled = false;
    }
  }

  async function deleteSession(row) {
    const name = [row.provider_label, row.account_label].filter(Boolean).join(' · ');
    if (!confirm(name + ' 세션을 삭제할까요? 삭제하면 자동 수집이 멈춥니다.')) return;
    const response = await apiFetch(buildSessionAddress(row), { method: 'DELETE' });
    if (!response.ok) showToast(page.describeError((await page.readResponseBody(response)).error), 'error');
    await loadCollector();
  }

  /* ---------- 4. 시작 ---------- */
  document.addEventListener('DOMContentLoaded', function () {
    el('collector-run').addEventListener('click', onRunClicked);
    el('collector-rows').addEventListener('click', onProviderRowClicked);
    el('session-cancel').addEventListener('click', function () { el('session-modal').close(); });
    el('session-form').addEventListener('submit', onSessionFormSubmitted);
    el('account-choice-list').addEventListener('click', onAccountChosen);
    el('ledger-refresh').addEventListener('click', loadCollector);
    loadCollector();
  });
})();
