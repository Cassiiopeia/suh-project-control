/* 관리자 키 입력 창: 저장 전에 확인하고, 틀리면 창을 닫지 않고 이유를 보여 줌 */
(function () {
    const KEY_MESSAGES = {
    aiOnly: '이 키는 AI 호출용이라 관리 화면을 열 수 없어요. 관리자 키를 넣어 주세요.',
    wrong: '맞지 않는 키예요. 다시 확인해 주세요.',
    busy: '확인 요청이 많았어요. 잠시 뒤 다시 눌러 주세요.',
    unreachable: '서버에 닿지 않아 확인하지 못했어요. 키 문제는 아니에요. 잠시 뒤 다시 눌러 주세요.',
    stored: '저장된 키로는 열 수 없어요. 관리자 키를 다시 넣어 주세요.',
  };
  const KEY_CHECK_TIMEOUT_MILLISECONDS = 10000;
  let isCheckingKey = false;

  const getKeyElement = function (id) { return document.getElementById(id); };

  function showKeyMessage(kind) {
    const message = getKeyElement('api-key-message');
    message.textContent = kind ? KEY_MESSAGES[kind] : '';
    message.hidden = !kind;
  }

  function setKeyVisible(isVisible) {
    getKeyElement('api-key-input').type = isVisible ? 'text' : 'password';
    getKeyElement('api-key-visibility').textContent = isVisible ? '숨기기' : '보기';
  }

  /* 이미 열려 있으면 입력 중인 글과 안내를 그대로 둠 */
  function showKeyModal(messageKind) {
    const modal = getKeyElement('api-key-modal');
    if (modal.open) return;
    getKeyElement('api-key-input').value = '';
    setKeyVisible(false);
    showKeyMessage(messageKind);
    modal.showModal();
  }

  /* 키를 실어 GET 1번 > 상태 코드 (연결 실패·시간 초과는 0) */
  async function requestStatusWithKey(url, key) {
    const controller = new AbortController();
    const timer = setTimeout(function () { controller.abort(); }, KEY_CHECK_TIMEOUT_MILLISECONDS);
    try {
      const response = await fetch(url, { headers: { 'X-API-Key': key }, cache: 'no-store', signal: controller.signal });
      return response.status;
    } catch (error) {
      return 0;
    } finally {
      clearTimeout(timer);
    }
  }

  /* 관리 API 로 확인 > 거절이면 health 로 AI 호출 키인지 구분 */
  async function diagnoseKey(key) {
    // 헤더에 실을 수 없는 글자 (한글 자판 등)
    if (/[^\x21-\x7e]/.test(key)) return 'wrong';
    const checkTargets = getKeyElement('api-key-modal').dataset;
    const adminStatus = await requestStatusWithKey(checkTargets.checkUrl, key);
    if (adminStatus >= 200 && adminStatus < 300) return 'valid';
    if (adminStatus !== 401) return adminStatus === 429 ? 'busy' : 'unreachable';
    const healthStatus = await requestStatusWithKey(checkTargets.healthUrl, key);
    if (healthStatus >= 200 && healthStatus < 300) return 'aiOnly';
    if (healthStatus === 401) return 'wrong';
    return healthStatus === 429 ? 'busy' : 'unreachable';
  }

  async function submitApiKey(event) {
    event.preventDefault();
    // 붙여넣기에 섞인 공백·줄바꿈 제거
    const key = getKeyElement('api-key-input').value.replace(/\s+/g, '');
    if (!key || isCheckingKey) return;
    const button = getKeyElement('api-key-submit');
    isCheckingKey = true;
    button.disabled = true;
    button.innerHTML = '<span class="loading loading-spinner loading-xs"></span>확인 중';
    showKeyMessage(null);
    const keyDiagnosis = await diagnoseKey(key);
    if (keyDiagnosis === 'valid') {
      localStorage.setItem(window.API_KEY_STORAGE, key);
      window.location.reload();
      return;
    }
    isCheckingKey = false;
    button.disabled = false;
    button.textContent = '저장';
    showKeyMessage(keyDiagnosis);
  }

  document.addEventListener('DOMContentLoaded', function () {
    getKeyElement('api-key-form').addEventListener('submit', submitApiKey);
    getKeyElement('api-key-input').addEventListener('input', function () { showKeyMessage(null); });
    getKeyElement('api-key-visibility').addEventListener('click', function () {
      setKeyVisible(getKeyElement('api-key-input').type === 'password');
    });
    getKeyElement('api-key-cancel').addEventListener('click', function () { getKeyElement('api-key-modal').close(); });
  });

  window.openApiKeyModal = showKeyModal;
})();
