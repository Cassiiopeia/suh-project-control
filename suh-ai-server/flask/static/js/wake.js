/* 컴퓨터 켜기 (Wake on LAN) 페이지. base: /admin/wake > API: ../wake/* */
(function () {
  const API = '../wake/computers';
  const CHECK_INTERVAL_MILLISECONDS = 3000;
  const ERROR_LABELS = {
    invalid_name: '이름은 1~60자로 입력하세요.',
    invalid_mac_address: 'MAC 주소 형식이 올바르지 않습니다.',
    invalid_host: '주소는 IPv4 또는 도메인으로 입력하세요.',
    invalid_wake_port: '포트는 1~65535 입니다.',
    invalid_check_port: '확인 포트는 1~65535 입니다.',
    duplicate_name: '같은 이름이 이미 있습니다.',
    computer_not_found: '이미 삭제된 컴퓨터입니다.',
    send_failed: '패킷을 보내지 못했습니다. 주소를 확인하세요.',
    store_unavailable: '저장소에 연결할 수 없습니다.',
  };
  const RESULT_LABELS = {
    sent: '패킷 보냄', confirmed: '켜짐 확인됨', no_response: '응답 없음', send_failed: '전송 실패',
  };
  const STATE_BADGES = {
    on: ['badge-success', '켜짐'],
    no_response: ['badge-ghost', '응답 없음'],
    uncheckable: ['badge-ghost', '확인 불가'],
    checking: ['badge-ghost', '확인 중'],
    waking: ['badge-warning', '켜지는 중'],
  };

  let computers = [];
  let bootWaitSeconds = 180;
  let editingId = null;
  let deletingId = null;
  const waiting = new Map();   // id > 켜기를 누른 시각(ms)
  const states = new Map();    // id > on | no_response | uncheckable
  const notes = new Map();     // id > 카드 안 진행 문구

  function findElement(id) { return document.getElementById(id); }

  async function request(path, options) {
    const response = await apiFetch(path, options);
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(ERROR_LABELS[payload.error] || '요청에 실패했습니다. (' + response.status + ')');
    return payload;
  }

  // 목록
  async function loadComputers() {
    try {
      const listing = await request(API);
      computers = listing.computers;
      bootWaitSeconds = listing.boot_wait_seconds;
      render();
      computers.filter((c) => !waiting.has(c.id)).forEach((c) => refreshState(c.id));
    } catch (e) {
      findElement('computer-list').innerHTML = '<div class="alert alert-error text-sm">' + escapeHtml(e.message) + '</div>';
    }
  }

  function describeLast(c) {
    if (!c.last_woken_at) return '켠 기록 없음';
    return new Date(c.last_woken_at).toLocaleString('ko-KR') + ' · ' + (RESULT_LABELS[c.last_wake_result] || '-');
  }

  function card(c) {
    const state = waiting.has(c.id) ? 'waking' : (states.get(c.id) || (c.check_port ? 'checking' : 'uncheckable'));
    const badge = STATE_BADGES[state];
    return '<div class="card bg-base-100 shadow border border-base-300" data-id="' + c.id + '">' +
      '<div class="card-body p-4 gap-2">' +
      '<div class="flex items-center justify-between gap-2">' +
      '<h2 class="card-title text-base break-all"><i data-lucide="monitor" class="size-5 text-primary"></i>' + escapeHtml(c.name) + '</h2>' +
      '<span class="badge badge-sm shrink-0 ' + badge[0] + '">' + badge[1] + '</span></div>' +
      '<dl class="text-xs space-y-1">' +
      '<div class="flex justify-between gap-2"><dt class="opacity-60">주소</dt><dd class="font-mono break-all" data-secret>' + escapeHtml(c.host) + ':' + c.wake_port + '</dd></div>' +
      '<div class="flex justify-between gap-2"><dt class="opacity-60">MAC</dt><dd class="font-mono" data-secret>' + escapeHtml(c.mac_address) + '</dd></div>' +
      '<div class="flex justify-between gap-2"><dt class="opacity-60">켜짐 확인</dt><dd>' + (c.check_port ? 'TCP ' + c.check_port : '포트 없음') + '</dd></div>' +
      '<div class="flex justify-between gap-2"><dt class="opacity-60">마지막 켜기</dt><dd class="text-right">' + escapeHtml(describeLast(c)) + '</dd></div></dl>' +
      '<p class="text-xs text-warning min-h-4" role="status">' + escapeHtml(notes.get(c.id) || '') + '</p>' +
      '<div class="flex gap-2">' +
      '<button class="btn btn-primary btn-sm flex-1" data-action="wake"' + (waiting.has(c.id) ? ' disabled' : '') + '><i data-lucide="power" class="size-4"></i>켜기</button>' +
      '<button class="btn btn-outline btn-sm" data-action="edit" title="수정"><i data-lucide="pencil" class="size-4"></i></button>' +
      '<button class="btn btn-outline btn-error btn-sm" data-action="delete" title="삭제"><i data-lucide="trash-2" class="size-4"></i></button>' +
      '</div></div></div>';
  }

  function render() {
    findElement('computer-list').innerHTML = computers.length
      ? computers.map(card).join('')
      : '<div class="text-center text-sm opacity-50 py-8">등록한 컴퓨터가 없습니다.</div>';
    if (window.lucide) window.lucide.createIcons();
  }

  function replace(computer) {
    computers = computers.map((c) => (c.id === computer.id ? computer : c));
  }

  // 상태 확인과 켜기
  async function refreshState(id) {
    try {
      const checked = await request(API + '/' + id + '/state?t=' + Date.now());
      states.set(id, checked.state);
      replace(checked.computer);
      render();
      return checked.state;
    } catch (e) {
      console.warn('wake state failed', e);
      return null;
    }
  }

  async function wake(id) {
    notes.delete(id);
    try {
      replace(await request(API + '/' + id + '/wake', { method: 'POST', body: '{}' }));
    } catch (e) {
      showToast(escapeHtml(e.message), 'error');
      await loadComputers();
      return;
    }
    const computer = computers.find((c) => c.id === id);
    if (!computer.check_port) {
      notes.set(id, '패킷을 보냈습니다. 확인 포트가 없어 켜졌는지는 알 수 없습니다.');
      render();
      return;
    }
    waiting.set(id, Date.now());
    follow(id);
  }

  function describeWaiting(startedAt) {
    return '패킷 보냄 · 켜지는 중 ' + Math.round((Date.now() - startedAt) / 1000) + '초';
  }

  // 확인 요청과 별개로 지난 시간만 1초마다 갱신
  setInterval(() => {
    waiting.forEach((startedAt, id) => {
      notes.set(id, describeWaiting(startedAt));
      const line = findElement('computer-list').querySelector('[data-id="' + id + '"] [role=status]');
      if (line) line.textContent = notes.get(id);
    });
  }, 1000);

  async function follow(id) {
    const startedAt = waiting.get(id);
    if (startedAt === undefined) return;
    const elapsedSeconds = Math.round((Date.now() - startedAt) / 1000);
    notes.set(id, describeWaiting(startedAt));
    render();
    const state = await refreshState(id);
    if (state === 'on') {
      waiting.delete(id);
      notes.set(id, '켜짐 확인됨 (' + Math.round((Date.now() - startedAt) / 1000) + '초)');
    } else if (elapsedSeconds > bootWaitSeconds) {
      waiting.delete(id);
      notes.set(id, bootWaitSeconds + '초 동안 응답 없음');
      await refreshState(id);
    } else {
      setTimeout(() => follow(id), CHECK_INTERVAL_MILLISECONDS);
      return;
    }
    render();
  }

  // 등록·수정·삭제
  function openForm(computer) {
    const form = findElement('computer-form');
    form.reset();
    editingId = computer ? computer.id : null;
    findElement('computer-modal-title').textContent = computer ? '컴퓨터 수정' : '컴퓨터 등록';
    if (computer) {
      ['name', 'mac_address', 'host', 'wake_port', 'check_port'].forEach((key) => {
        form.elements[key].value = computer[key] === null ? '' : computer[key];
      });
    }
    findElement('computer-modal').showModal();
  }

  async function save(event) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.target).entries());
    try {
      await request(editingId ? API + '/' + editingId : API, {
        method: editingId ? 'PUT' : 'POST', body: JSON.stringify(body),
      });
      findElement('computer-modal').close();
      if (editingId) states.delete(editingId);
      showToast('저장했습니다.', 'success');
      await loadComputers();
    } catch (e) {
      showToast(escapeHtml(e.message), 'error');
    }
  }

  async function remove() {
    findElement('delete-modal').close();
    try {
      await request(API + '/' + deletingId, { method: 'DELETE' });
      waiting.delete(deletingId);
      showToast('삭제했습니다.', 'success');
    } catch (e) {
      showToast(escapeHtml(e.message), 'error');
    }
    await loadComputers();
  }

  findElement('computer-list').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-action]');
    if (!button) return;
    const id = Number(button.closest('[data-id]').dataset.id);
    const computer = computers.find((c) => c.id === id);
    if (button.dataset.action === 'wake') {
      button.disabled = true;
      wake(id);
    } else if (button.dataset.action === 'edit') {
      openForm(computer);
    } else {
      deletingId = id;
      findElement('delete-target').textContent = computer.name;
      findElement('delete-modal').showModal();
    }
  });
  findElement('computer-add').addEventListener('click', () => openForm(null));
  findElement('computer-cancel').addEventListener('click', () => findElement('computer-modal').close());
  findElement('computer-form').addEventListener('submit', save);
  findElement('delete-confirm').addEventListener('click', remove);
  loadComputers();
})();
