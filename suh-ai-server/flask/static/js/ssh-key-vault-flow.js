/* SSH 비밀 키 받기 창과 보관함 흐름 (#238)
   받기 창: 원문은 이 파일 변수에만 두고 닫으면 비움 (서버·콘솔·저장소에 남기지 않음)
   보관 키 받기: 암호문 받기 > 지금 관리자 키로 풀기 > 실패 시 이전 관리자 키로 풀고 지금 키로 다시 잠그기 */
(function () {
  const API = '../ssh-keys';
  const DOWNLOAD_MIME_TYPE = 'application/octet-stream';  // text/plain 이면 브라우저가 .txt 를 붙임
  let heldPrivateKeyText = '';
  let heldFileName = '';
  let pendingRelock = null;  // { key, vault } 다시 잠그기 대기 중인 보관 키

  function getElement(id) { return document.getElementById(id); }

  function settings() { return JSON.parse(getElement('ssh-key-page-settings').textContent); }

  function fileNameFor(deviceName) {
    const safeName = String(deviceName || 'key').toLowerCase().replace(/[^a-z0-9-]+/g, '-').replace(/^-+|-+$/g, '');
    return 'id_ed25519_' + (safeName || 'key');
  }

  function isSecureContextForKeys() {
    return window.isSecureContext && (location.protocol === 'https:' || location.hostname === 'localhost' ||
      location.hostname === '127.0.0.1');
  }

  function wipeHeldKey() {
    heldPrivateKeyText = '';
    heldFileName = '';
  }

  // 받기 창 열기: { privateKeyText, fileName, title, storeNote }
  function showPrivateKey(options) {
    heldPrivateKeyText = options.privateKeyText;
    heldFileName = options.fileName;
    getElement('ssh-key-private-title').textContent = options.title;
    getElement('ssh-key-private-download-text').textContent = '비밀 키 다운로드 (' + options.fileName + ')';
    getElement('ssh-key-private-store-note').textContent = options.storeNote || '';
    window.sshKeyGuides.showGuide(options.fileName, settings());
    getElement('ssh-key-private-modal').showModal();
  }

  function downloadHeldKey() {
    if (!heldPrivateKeyText) {
      window.showToast('창을 다시 열어 주세요. 닫으면 비밀 키를 지워요.', 'warning');
      return;
    }
    const url = URL.createObjectURL(new Blob([heldPrivateKeyText], { type: DOWNLOAD_MIME_TYPE }));
    const link = document.createElement('a');
    link.href = url;
    link.download = heldFileName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function currentAdminKey() { return window.getAdminApiKey(); }

  async function fetchVault(fingerprint) {
    const response = await apiFetch(API + '/vault?fingerprint=' + encodeURIComponent(fingerprint));
    const payload = await response.json();
    if (!response.ok || !payload.success) {
      throw new Error((payload.error || '보관한 비밀 키를 받지 못했어요.') + ' (' + (payload.code || response.status) + ')');
    }
    return payload.vault;
  }

  function showStoredKey(key, privateKeyText, title) {
    showPrivateKey({ privateKeyText: privateKeyText, fileName: fileNameFor(key.label), title: title,
      storeNote: '보관한 키예요. 이 창을 닫아도 다시 받을 수 있어요.' });
  }

  // 보관 키 받기 (목록의 "비밀 키 받기")
  async function downloadStoredKey(key) {
    if (!isSecureContextForKeys()) {
      window.showToast('HTTPS 주소로 열어야 받을 수 있어요. (SSHKEY-HTTPS-001)', 'error');
      return;
    }
    let vault;
    try {
      vault = await fetchVault(key.fingerprint);
    } catch (error) {
      window.showToast(window.escapeHtml(error.message), 'error');
      return;
    }
    try {
      const privateKeyText = await window.sshKeyCrypto.decryptFromVault(vault, currentAdminKey(), key.fingerprint);
      showStoredKey(key, privateKeyText, '보관한 비밀 키를 받아요');
    } catch (error) {
      if (!(error instanceof window.sshKeyCrypto.VaultDecryptError)) throw error;
      pendingRelock = { key: key, vault: vault };
      getElement('ssh-key-relock-old-key').value = '';
      getElement('ssh-key-relock-error').hidden = true;
      getElement('ssh-key-relock-modal').showModal();
    }
  }

  // 이전 관리자 키로 풀기 > 지금 관리자 키로 다시 암호화 > 교체 저장 > 받기 창
  async function submitRelock(event) {
    event.preventDefault();
    const errorElement = getElement('ssh-key-relock-error');
    const oldKeyInput = getElement('ssh-key-relock-old-key');
    const submitButton = getElement('ssh-key-relock-submit');
    const relock = pendingRelock;
    if (!relock) return;
    submitButton.disabled = true;
    errorElement.hidden = true;
    try {
      let privateKeyText;
      try {
        privateKeyText = await window.sshKeyCrypto.decryptFromVault(relock.vault, oldKeyInput.value, relock.key.fingerprint);
      } catch (error) {
        errorElement.textContent = '이 관리자 키로도 풀리지 않아요. 이 키를 지우고 새로 만들어 주세요. (SSHKEY-VAULT-002)';
        errorElement.hidden = false;
        return;
      }
      const newVault = await window.sshKeyCrypto.encryptForVault(privateKeyText, currentAdminKey(), relock.key.fingerprint);
      const response = await apiFetch(API + '/vault', { method: 'PUT',
        body: JSON.stringify({ fingerprint: relock.key.fingerprint, vault: newVault }) });
      const payload = await response.json();
      if (!response.ok || !payload.success) {
        errorElement.textContent = (payload.error || '다시 잠그지 못했어요.') + ' (' + (payload.code || response.status) + ')';
        errorElement.hidden = false;
        return;
      }
      getElement('ssh-key-relock-modal').close();
      showStoredKey(relock.key, privateKeyText, '지금 관리자 키로 다시 잠갔어요');
    } finally {
      oldKeyInput.value = '';
      submitButton.disabled = false;
    }
  }

  function bindEvents() {
    getElement('ssh-key-private-download').addEventListener('click', downloadHeldKey);
    // 받기 창이 어떤 방법으로 닫혀도 원문 비움 (닫기 버튼·Esc·바깥 클릭 공통)
    getElement('ssh-key-private-modal').addEventListener('close', wipeHeldKey);
    getElement('ssh-key-relock-modal').addEventListener('close', function () {
      pendingRelock = null;
      getElement('ssh-key-relock-old-key').value = '';
    });
    getElement('ssh-key-relock-form').addEventListener('submit', submitRelock);
  }

  bindEvents();
  window.sshKeyVaultFlow = {
    showPrivateKey: showPrivateKey, downloadStoredKey: downloadStoredKey, fileNameFor: fileNameFor,
    isSecureContextForKeys: isSecureContextForKeys, currentAdminKey: currentAdminKey,
  };
})();
