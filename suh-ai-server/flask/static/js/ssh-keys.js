/* SSH 키 관리 화면 (#238): 목록 > 새 키 만들기(브라우저 생성, 공개 키만 등록) / 붙여넣기 / 이름·용도 / 삭제
   새 키 비밀 키는 서버로 보내지 않음: 보관을 켜면 관리자 키로 암호화한 암호문만 보냄 */
(function () {
  const API = '../ssh-keys';
  const ROLE_LABELS = { computer: '일반 컴퓨터', ci_deploy: '자동 배포 (CI)', tunnel: '터널·자동 접속' };
  const KEY_TYPE_LABELS = { 'ssh-ed25519': 'ED25519', 'ssh-rsa': 'RSA', 'ecdsa-sha2-nistp256': 'ECDSA 256',
    'ecdsa-sha2-nistp384': 'ECDSA 384', 'ecdsa-sha2-nistp521': 'ECDSA 521', 'sk-ssh-ed25519@openssh.com': '보안 키 ED25519',
    'sk-ecdsa-sha2-nistp256@openssh.com': '보안 키 ECDSA' };
  const DATE_FORMAT = new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit',
    day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false });
  const settings = JSON.parse(document.getElementById('ssh-key-page-settings').textContent);
  let keys = [];
  let deletingKey = null;
  let editingKey = null;

  function getElement(id) { return document.getElementById(id); }
  function formatDate(text) { return text ? DATE_FORMAT.format(new Date(text)) : '기록 없음'; }
  function setError(id, message) { const element = getElement(id); element.textContent = message || ''; element.hidden = !message; }
  function errorText(payload, status) { return (payload.error || '요청을 처리하지 못했어요.') + ' (' + (payload.code || status) + ')'; }

  async function requestJson(method, body) {
    const response = await apiFetch(API, { method: method, body: body ? JSON.stringify(body) : undefined });
    const payload = await response.json().catch(function () { return {}; });
    return { isOk: response.ok && payload.success, payload: payload, status: response.status };
  }

  // 목록
  async function loadKeys() {
    try {
      const response = await apiFetch(API + '?t=' + Date.now());
      const payload = await response.json();
      if (!response.ok || !payload.success) throw new Error(errorText(payload, response.status));
      keys = payload.keys;
      renderKeys(payload);
    } catch (error) {
      getElement('ssh-key-list').innerHTML = '<div class="text-sm text-error py-6 text-center">' +
        window.escapeHtml(error.message || '목록을 불러오지 못했어요. (SSHKEY-NET-001)') + '</div>';
    }
  }

  function renderKeys(payload) {
    getElement('ssh-key-count').textContent = keys.length + '개';
    getElement('ssh-key-unreadable').hidden = !payload.unreadable_line_count;
    getElement('ssh-key-unreadable-text').textContent = '키 파일에 읽지 못한 줄이 ' + payload.unreadable_line_count +
      '개 있어요. 지우지 않고 그대로 둬요.';
    const list = getElement('ssh-key-list');
    list.innerHTML = '';
    keys.forEach(function (key) { list.appendChild(renderKeyRow(key)); });
    window.lucide.createIcons();
  }

  function badge(text, className) {
    const element = document.createElement('span');
    element.className = 'badge badge-sm ' + className;
    element.textContent = text;
    return element;
  }

  function actionButton(icon, text, className, handler) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-sm ' + className;
    button.innerHTML = '<i data-lucide="' + icon + '" class="size-4"></i>';
    button.append(text);
    button.addEventListener('click', handler);
    return button;
  }

  function renderKeyRow(key) {
    const row = document.createElement('div');
    row.className = 'py-4 space-y-2';
    const header = document.createElement('div');
    header.className = 'flex flex-wrap items-center gap-2';
    const title = document.createElement('span');
    title.className = 'font-semibold';
    title.textContent = key.label;
    header.append(title, badge(ROLE_LABELS[key.role] || key.role, key.is_protected_role ? 'badge-warning' : 'badge-ghost'),
      badge(key.has_vault ? '비밀 키 보관됨' : '비밀 키 없음', key.has_vault ? 'badge-success' : 'badge-ghost'));
    if (key.has_options) header.append(badge('옵션 붙은 줄', 'badge-info'));
    const details = document.createElement('div');
    details.className = 'grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1 text-xs';
    [['종류', KEY_TYPE_LABELS[key.key_type] || key.key_type], ['지문', key.fingerprint],
      ['추가', key.added_at ? formatDate(key.added_at) : '기록 없음 (이 화면 밖에서 추가)'],
      ['마지막 접속', key.last_login_at ? formatDate(key.last_login_at) + ' · ' + key.login_user : '기록 없음']]
      .forEach(function (pair) {
        const cell = document.createElement('div');
        cell.innerHTML = '<span class="opacity-60">' + pair[0] + '</span> ';
        const value = document.createElement('span');
        value.className = pair[0] === '지문' ? 'font-mono break-all' : '';
        value.textContent = pair[1];
        cell.appendChild(value);
        details.appendChild(cell);
      });
    const publicKey = document.createElement('pre');
    publicKey.className = 'bg-base-200 rounded-lg p-2 text-xs overflow-x-auto whitespace-pre-wrap break-all';
    publicKey.textContent = key.public_key;
    const actions = document.createElement('div');
    actions.className = 'flex flex-wrap gap-2';
    actions.append(
      actionButton('copy', '공개 키 복사', 'btn-ghost', function () { copyText(key.public_key); }),
      actionButton('file-down', '.pub 다운로드', 'btn-ghost', function () { downloadPublicKey(key); }));
    if (key.has_vault) {
      actions.append(actionButton('file-key', '비밀 키 다운로드', 'btn-outline btn-primary',
        function () { window.sshKeyVaultFlow.downloadStoredKey(key); }));
    }
    actions.append(actionButton('pencil', '이름·용도', 'btn-ghost', function () { openEdit(key); }),
      actionButton('trash-2', '지우기', 'btn-ghost text-error', function () { openDelete(key); }));
    row.append(header, details, publicKey, actions);
    return row;
  }

  function copyText(text) {
    navigator.clipboard.writeText(text).then(function () { window.showToast('복사했어요', 'success'); });
  }

  function downloadPublicKey(key) {
    const url = URL.createObjectURL(new Blob([key.public_key + '\n'], { type: 'application/octet-stream' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = window.sshKeyVaultFlow.fileNameFor(key.label) + '.pub';
    link.click();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  // 새 키 만들기: 생성 > (보관 시) 관리자 키로 암호화 > 공개 키 등록 > 받기 창
  async function submitCreate(event) {
    event.preventDefault();
    setError('ssh-key-create-error', '');
    if (!window.sshKeyVaultFlow.isSecureContextForKeys()) {
      setError('ssh-key-create-error', 'HTTPS 주소로 열어야 키를 만들 수 있어요. (SSHKEY-HTTPS-001)');
      return;
    }
    if (!(await window.sshKeyCrypto.isEd25519Supported())) {
      setError('ssh-key-create-error', '이 브라우저는 키 만들기를 지원하지 않아요. 최신 Chrome·Safari·Firefox 를 쓰거나 공개 키 붙여넣기를 써 주세요. (SSHKEY-BROWSER-001)');
      return;
    }
    const deviceName = getElement('ssh-key-create-device').value.trim();
    const isStoring = getElement('ssh-key-create-store').checked;
    const submitButton = getElement('ssh-key-create-submit');
    submitButton.disabled = true;
    let generated = null;
    try {
      generated = await window.sshKeyCrypto.generateEd25519KeyPair(deviceName);
      const body = { public_key: generated.publicKeyLine, label: deviceName, role: getElement('ssh-key-create-role').value };
      if (isStoring) {
        body.vault = await window.sshKeyCrypto.encryptForVault(generated.privateKeyText,
          window.sshKeyVaultFlow.currentAdminKey(), generated.fingerprint);
        body.fingerprint = generated.fingerprint;
      }
      const result = await requestJson('POST', body);
      if (!result.isOk) {
        setError('ssh-key-create-error', errorText(result.payload, result.status));
        return;
      }
      getElement('ssh-key-create-modal').close();
      window.sshKeyVaultFlow.showPrivateKey({ privateKeyText: generated.privateKeyText,
        fileName: window.sshKeyVaultFlow.fileNameFor(deviceName), title: '키를 만들었어요',
        storeNote: isStoring ? '보관해 두었어요. 나중에 이 화면에서 다시 받을 수 있어요.'
          : '보관하지 않았어요. 이 창을 닫으면 다시 받을 수 없으니 지금 받아 두세요.' });
      loadKeys();
    } catch (error) {
      setError('ssh-key-create-error', '키를 만들지 못했어요. (SSHKEY-BROWSER-002)');
    } finally {
      if (generated) generated.privateKeyText = '';
      submitButton.disabled = false;
    }
  }

  async function submitPaste(event) {
    event.preventDefault();
    setError('ssh-key-paste-error', '');
    const result = await requestJson('POST', { public_key: getElement('ssh-key-paste-text').value,
      label: getElement('ssh-key-paste-label').value, role: getElement('ssh-key-paste-role').value });
    if (!result.isOk) {
      setError('ssh-key-paste-error', errorText(result.payload, result.status));
      return;
    }
    getElement('ssh-key-paste-modal').close();
    window.showToast('공개 키를 등록했어요', 'success');
    loadKeys();
  }

  function openEdit(key) {
    editingKey = key;
    getElement('ssh-key-edit-fingerprint').textContent = key.fingerprint;
    getElement('ssh-key-edit-label').value = key.label;
    getElement('ssh-key-edit-role').value = key.role;
    setError('ssh-key-edit-error', '');
    getElement('ssh-key-edit-modal').showModal();
  }

  async function submitEdit(event) {
    event.preventDefault();
    const result = await requestJson('PATCH', { fingerprint: editingKey.fingerprint,
      label: getElement('ssh-key-edit-label').value, role: getElement('ssh-key-edit-role').value });
    if (!result.isOk) {
      setError('ssh-key-edit-error', errorText(result.payload, result.status));
      return;
    }
    getElement('ssh-key-edit-modal').close();
    window.showToast('저장했어요', 'success');
    loadKeys();
  }

  // 삭제 확인: 마지막 키 / 배포·터널 용도 / 최근 접속 키는 결과를 미리 알림
  function openDelete(key) {
    deletingKey = key;
    getElement('ssh-key-delete-label').textContent = key.label;
    getElement('ssh-key-delete-fingerprint').textContent = key.fingerprint;
    const consequences = ['이 키로는 더 이상 AI 서버에 접속하지 못해요.'];
    if (key.has_vault) consequences.push('보관한 비밀 키도 함께 지워져요.');
    const list = getElement('ssh-key-delete-consequences');
    list.innerHTML = '';
    consequences.forEach(function (text) { const item = document.createElement('li'); item.textContent = text; list.appendChild(item); });
    const isLastKey = keys.length <= 1;
    const needsAck = key.is_protected_role || key.is_recently_used;
    const ackText = key.is_protected_role
      ? ROLE_LABELS[key.role] + ' 용도 키예요. 지우면 그 접속(배포·터널)이 바로 끊겨요. 알고 지울게요.'
      : '최근 ' + settings.recently_used_hours + '시간 안에 이 키로 접속한 기록이 있어요. 알고 지울게요.';
    getElement('ssh-key-delete-ack-row').hidden = !needsAck || isLastKey;
    getElement('ssh-key-delete-ack-text').textContent = ackText;
    getElement('ssh-key-delete-ack').checked = false;
    setError('ssh-key-delete-error', isLastKey ? '마지막 남은 키는 지울 수 없어요. 새 키를 먼저 등록해 주세요. (SSHKEY-008)' : '');
    getElement('ssh-key-delete-submit').disabled = isLastKey;
    getElement('ssh-key-delete-modal').showModal();
  }

  async function submitDelete() {
    const needsAck = !getElement('ssh-key-delete-ack-row').hidden;
    if (needsAck && !getElement('ssh-key-delete-ack').checked) {
      setError('ssh-key-delete-error', '확인 칸을 체크해 주세요.');
      return;
    }
    const result = await requestJson('DELETE', { fingerprint: deletingKey.fingerprint });
    if (!result.isOk) {
      setError('ssh-key-delete-error', errorText(result.payload, result.status));
      return;
    }
    getElement('ssh-key-delete-modal').close();
    window.showToast('키를 지웠어요', 'success');
    loadKeys();
  }

  function fillRoleSelects() {
    document.querySelectorAll('[data-role-select]').forEach(function (select) {
      select.innerHTML = '';
      settings.roles.forEach(function (role) { select.add(new Option(ROLE_LABELS[role] || role, role)); });
    });
  }

  function bindEvents() {
    getElement('ssh-https-warning').hidden = window.sshKeyVaultFlow.isSecureContextForKeys();
    getElement('ssh-key-create-open').addEventListener('click', function () {
      getElement('ssh-key-create-form').reset();
      getElement('ssh-key-create-file-preview').textContent = '기기이름';
      setError('ssh-key-create-error', '');
      getElement('ssh-key-create-modal').showModal();
    });
    getElement('ssh-key-create-device').addEventListener('input', function (event) {
      getElement('ssh-key-create-file-preview').textContent = event.target.value.trim() || '기기이름';
    });
    getElement('ssh-key-paste-open').addEventListener('click', function () {
      getElement('ssh-key-paste-form').reset();
      setError('ssh-key-paste-error', '');
      getElement('ssh-key-paste-modal').showModal();
    });
    getElement('ssh-key-create-form').addEventListener('submit', submitCreate);
    getElement('ssh-key-paste-form').addEventListener('submit', submitPaste);
    getElement('ssh-key-edit-form').addEventListener('submit', submitEdit);
    getElement('ssh-key-delete-submit').addEventListener('click', submitDelete);
    document.querySelectorAll('[data-close-modal]').forEach(function (button) {
      button.addEventListener('click', function () { button.closest('dialog').close(); });
    });
  }

  fillRoleSelects();
  bindEvents();
  loadKeys();
})();
