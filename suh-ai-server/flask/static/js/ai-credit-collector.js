/* AI 크레딧 자동 수집 카드 (#237). API: ../ai-credit/collector
   흐름: 상태 조회 > 제공자별 행(상태 · 마지막 수집 · 세션 올리기/삭제) > 지금 수집(끝날 때까지 상태 다시 조회 > 장부 새로 고침) */
(function () {
  const page = window.aiCreditPage;
  const el = page.getElement;
  const escapeHtml = window.escapeHtml;
  const API = '../ai-credit/collector';
  // 수집 중 상태 다시 조회 간격 (밀리초)
  const RUNNING_POLL_MILLISECONDS = 3000;
  // status 코드 > 배지 (never 아직 수집 전, ok 정상, login_required 세션 만료, failed 그 외 실패)
  const STATUS_BADGES = {
    never: { label: '수집 대기', badgeClass: 'badge-ghost', icon: 'clock' },
    ok: { label: '정상', badgeClass: 'badge-success', icon: 'check' },
    login_required: { label: '다시 로그인 필요', badgeClass: 'badge-warning', icon: 'log-in' },
    failed: { label: '수집 실패', badgeClass: 'badge-error', icon: 'triangle-alert' },
  };
  const NO_SESSION_BADGE = { label: '세션 없음', badgeClass: 'badge-ghost', icon: 'circle-off' };

  // 좁은 화면: 행 > 2칸 격자(서비스·상태 / 마지막 수집 / 세션 시각 / 버튼), 머리글 숨김은 ai_credit.html (#246)
  const PROVIDER_ROW_CLASS = 'max-sm:grid max-sm:grid-cols-[1fr_auto] max-sm:items-center';
  const MOMENT_CELL_CLASS = 'text-xs max-sm:col-span-2 max-sm:py-0.5';

  let collector = { providers: [], is_running: false, is_secret_configured: true, interval_hours: 0 };
  // 세션을 올리는 중인 제공자 코드
  let uploadingProviderCode = null;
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
      const hasJustFinished = collector.is_running && !responseBody.is_running;
      collector = responseBody;
      renderCollector();
      scheduleRunningPoll();
      // 수집이 방금 끝남 > 장부 카드·요약 갱신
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

  function renderProviderRow(provider) {
    const badge = provider.has_session ? (STATUS_BADGES[provider.status] || STATUS_BADGES.never) : NO_SESSION_BADGE;
    const errorHint = provider.status === 'failed' && provider.last_error
      ? ' <span class="text-xs opacity-60">[' + escapeHtml(provider.last_error) + ']</span>' : '';
    return '<tr class="' + PROVIDER_ROW_CLASS + '" data-provider-code="' + escapeHtml(provider.provider) + '">' +
      '<td class="font-bold">' + escapeHtml(provider.provider_label) + '</td>' +
      '<td class="max-sm:text-right"><span class="badge ' + badge.badgeClass + ' badge-sm gap-1 whitespace-nowrap"><i data-lucide="' + badge.icon + '" class="size-3"></i>' + badge.label + '</span>' + errorHint + '</td>' +
      renderMomentCell('마지막 수집', provider.last_collected_at) +
      renderMomentCell('세션 올린 시각', provider.uploaded_at) +
      '<td class="text-right whitespace-nowrap max-sm:col-span-2">' +
        '<button class="btn btn-ghost btn-xs" data-action="upload"><i data-lucide="upload" class="size-3"></i>세션 올리기</button>' +
        (provider.has_session ? '<button class="btn btn-ghost btn-xs text-error" data-action="delete-session" aria-label="세션 삭제"><i data-lucide="trash-2" class="size-3"></i></button>' : '') +
      '</td></tr>';
  }

  // 좁은 화면은 머리글이 없어 칸 안에 라벨 표시
  function renderMomentCell(label, isoText) {
    return '<td class="' + MOMENT_CELL_CLASS + '"><span class="sm:hidden opacity-60">' + label + ' </span>' + renderMoment(isoText) + '</td>';
  }

  function renderMoment(isoText) {
    if (!isoText) return '<span class="opacity-60">없음</span>';
    return escapeHtml(page.formatDateTime(isoText)) + ' <span class="opacity-60">(' + escapeHtml(page.formatElapsedTime(isoText)) + ')</span>';
  }

  // 수집 중일 때만 주기적으로 다시 조회 (끝나면 멈춤)
  function scheduleRunningPoll() {
    clearTimeout(runningPollTimer);
    if (collector.is_running) runningPollTimer = setTimeout(loadCollector, RUNNING_POLL_MILLISECONDS);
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

  /* ---------- 3. 세션 올리기 · 삭제 ---------- */
  function findProvider(event) {
    const control = event.target.closest('[data-action]');
    const row = control && control.closest('[data-provider-code]');
    const provider = row && collector.providers.find(function (item) { return item.provider === row.dataset.providerCode; });
    return provider ? { action: control.dataset.action, provider: provider } : null;
  }

  async function onProviderRowClicked(event) {
    const rowAction = findProvider(event);
    if (!rowAction) return;
    if (rowAction.action === 'upload') openSessionModal(rowAction.provider);
    if (rowAction.action === 'delete-session') await deleteSession(rowAction.provider);
  }

  function openSessionModal(provider) {
    uploadingProviderCode = provider.provider;
    el('session-modal-title').textContent = provider.provider_label + ' 세션 올리기';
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
      const response = await apiFetch(API + '/sessions/' + encodeURIComponent(uploadingProviderCode), {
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

  async function deleteSession(provider) {
    if (!confirm(provider.provider_label + ' 세션을 삭제할까요? 삭제하면 자동 수집이 멈춥니다.')) return;
    const response = await apiFetch(API + '/sessions/' + encodeURIComponent(provider.provider), { method: 'DELETE' });
    if (!response.ok) showToast(page.describeError((await page.readResponseBody(response)).error), 'error');
    await loadCollector();
  }

  /* ---------- 4. 시작 ---------- */
  document.addEventListener('DOMContentLoaded', function () {
    el('collector-run').addEventListener('click', onRunClicked);
    el('collector-rows').addEventListener('click', onProviderRowClicked);
    el('session-cancel').addEventListener('click', function () { el('session-modal').close(); });
    el('session-form').addEventListener('submit', onSessionFormSubmitted);
    el('ledger-refresh').addEventListener('click', loadCollector);
    loadCollector();
  });
})();
