/* 감사로그 전용 페이지 — 구조화 테이블 + 필터 + 키셋 페이징 + 자동 새로고침(10초)
   행위 라벨은 여기서만 관리한다: AuditAction enum 추가 시 ACTION_LABELS에 한 줄 추가 (없으면 코드 원문 표시) */
(function () {
  var API = '../audit/logs';

  var CATEGORY_META = {
    PALWORLD: { label: '팰월드', badge: 'badge-primary' },
    TTS: { label: 'TTS', badge: 'badge-secondary' },
    MODEL: { label: '모델', badge: 'badge-accent' },
    SYSTEM: { label: '시스템', badge: 'badge-neutral' },
    SUNSHINE: { label: 'Sunshine', badge: 'badge-info' },
    WAKE_ON_LAN: { label: '컴퓨터 켜기', badge: 'badge-primary' },
    CLAUDE_LOGIN: { label: 'Claude 로그인', badge: 'badge-warning' },
    CONTROL_TOWER: { label: '관제소', badge: 'badge-success' },
    AI_DB: { label: 'AI 서버 DB', badge: 'badge-error' },
    GBRAIN: { label: 'gbrain 서버', badge: 'badge-primary' },
    AI_CREDIT: { label: 'AI 크레딧', badge: 'badge-accent' },
    SSH_KEY: { label: 'SSH 키', badge: 'badge-warning' },
  };

  var ACTION_LABELS = {
    SERVER_START: '팰월드 서버 시작',
    SERVER_STOP: '팰월드 서버 중지',
    SERVER_RESTART: '팰월드 서버 재시작',
    SETTINGS_UPDATE: '팰월드 설정 변경',
    BACKUP_CREATE: '팰월드 백업 생성',
    SERVER_UPDATE: '팰월드 서버 업데이트',
    TTS_INSTALL: 'TTS 엔진 설치',
    TTS_START: 'TTS 엔진 시작',
    TTS_STOP: 'TTS 엔진 중지',
    TTS_VOICE_ADD: 'TTS 보이스 등록',
    TTS_VOICE_DELETE: 'TTS 보이스 삭제',
    MODEL_DELETE: '모델 삭제',
    MODEL_BENCHMARK: '한국어 모델 평가',
    MODEL_DOWNLOAD: '모델 다운로드',
    MODEL_DOWNLOAD_CANCEL: '모델 다운로드 취소',
    BENCHMARK_CREATE: '벤치마크 기동',
    BENCHMARK_RESULT: '벤치마크 결과 저장',
    SERVER_UPDATE_CHECK: '팰월드 업데이트 수동 검사',
    OLLAMA_START: 'Ollama 데몬 시작',
    OLLAMA_STOP: 'Ollama 데몬 중지',
    OLLAMA_RESTART: 'Ollama 데몬 재시작',
    OLLAMA_UNLOAD: 'VRAM 모델 Unload 청소',
    WAKE_COMPUTER_CREATE: '컴퓨터 등록',
    WAKE_COMPUTER_UPDATE: '컴퓨터 수정',
    WAKE_COMPUTER_DELETE: '컴퓨터 삭제',
    WAKE_COMPUTER_WAKE: '컴퓨터 켜기',
    SUNSHINE_START: 'Sunshine 서비스 시작',
    SUNSHINE_STOP: 'Sunshine 서비스 중지',
    SUNSHINE_RESTART: 'Sunshine 서비스 재시작',
    SUNSHINE_PAIR: 'Moonlight 기기 페어링 승인',
    SUNSHINE_UNPAIR: 'Moonlight 기기 페어링 해제',
    SUNSHINE_SESSION_CLOSE: 'Sunshine 스트리밍 세션 종료',
    CLAUDE_CODE_REQUEST: 'Claude 코드 요청',
    CLAUDE_CODE_ISSUED: 'Claude 코드 발급',
    CLAUDE_CODE_VIEW: 'Claude 코드 열람',
    CLAUDE_ACCOUNT_CREATE: 'Claude 계정 추가',
    CLAUDE_ACCOUNT_UPDATE: 'Claude 계정 수정',
    CLAUDE_ACCOUNT_DELETE: 'Claude 계정 삭제',
    CLAUDE_ACCOUNT_TEST: 'Claude 계정 접속 테스트',
    CONTROL_SERVICE_UPDATE: '관제소 서비스 변경',
    CONTROL_SERVICE_CREATE: '관제소 서비스 추가',
    CONTROL_SERVICE_DELETE: '관제소 서비스 삭제',
    CONTROL_PROJECT_UPDATE: '관제소 프로젝트 변경',
    CONTROL_PROJECT_CREATE: '관제소 프로젝트 추가',
    CONTROL_STATUS_PAGE_UPDATE: '관제소 상태 페이지 변경',
    CONTROL_PROJECT_INVITE: '관제소 프로젝트 초대 발급',
    CONTROL_PROJECT_ICON_UPDATE: '관제소 프로젝트 썸네일 변경',
    CONTROL_PROJECT_ICON_DELETE: '관제소 프로젝트 썸네일 삭제',
    CONTROL_APP_ATTENTION_SOURCE_SAVE: '관제소 앱 확인할 일 소스 저장',
    CONTROL_APP_ATTENTION_SOURCE_DELETE: '관제소 앱 확인할 일 소스 삭제',
    CONTROL_APP_ATTENTION_ITEM_OVERRIDE: '관제소 앱 확인할 일 항목 설정',
    CONTROL_APP_ATTENTION_SOURCE_TEST: '관제소 앱 확인할 일 연결 확인',
    CONTROL_EVENT_KIND_CREATE: '관제소 프로젝트 알림 종류 추가',
    CONTROL_EVENT_KIND_DELETE: '관제소 프로젝트 알림 종류 삭제',
    CONTROL_EVENT_TOKEN_ISSUE: '관제소 프로젝트 이벤트 토큰 발급',
    CONTROL_EVENT_TOKEN_REVOKE: '관제소 프로젝트 이벤트 토큰 폐기',
    CONTROL_DESTINATION_CREATE: '관제소 프로젝트 받을 곳 추가',
    CONTROL_DESTINATION_UPDATE: '관제소 프로젝트 받을 곳 사용 전환',
    CONTROL_DESTINATION_DELETE: '관제소 프로젝트 받을 곳 삭제',
    CONTROL_DESTINATION_TEST: '관제소 프로젝트 받을 곳 테스트 발송',
    AI_DB_DATABASE_CREATE: 'AI 서버 DB 만들기',
    AI_DB_DATABASE_DELETE: 'AI 서버 DB 삭제',
    AI_DB_ROLE_CREATE: 'AI 서버 DB 계정 만들기',
    AI_DB_ROLE_PASSWORD_RESET: 'AI 서버 DB 계정 비번 재발급',
    AI_DB_ROLE_DELETE: 'AI 서버 DB 계정 삭제',
    AI_DB_GRANT: 'AI 서버 DB 접속 권한 주기',
    AI_DB_REVOKE: 'AI 서버 DB 접속 권한 빼기',
    AI_DB_GBRAIN_PREPARE: 'AI 서버 DB 브레인 준비',
    // 팀원 읽기 권한: 기능 제거(#218), 과거 기록 표시용
    AI_DB_GBRAIN_READER_GRANT: 'AI 서버 DB 팀원 읽기 권한 주기 (제거된 기능)',
    AI_DB_GBRAIN_READER_REVOKE: 'AI 서버 DB 팀원 읽기 권한 빼기 (제거된 기능)',
    GBRAIN_START: 'gbrain 서버 시작',
    GBRAIN_STOP: 'gbrain 서버 중지',
    GBRAIN_RESTART: 'gbrain 서버 재시작',
    GBRAIN_ADMIN_LOGIN: 'gbrain 관리자 화면 로그인',
    GBRAIN_TOKEN_CREATE: 'gbrain MCP 토큰 발급',
    GBRAIN_TOKEN_REVOKE: 'gbrain MCP 토큰 폐기',
    GBRAIN_TEAM_CREATE: 'gbrain 팀 브레인 만들기',
    GBRAIN_MEMBER_CREATE: 'gbrain 팀원 추가',
    GBRAIN_MEMBER_UPDATE: 'gbrain 팀원 수정',
    GBRAIN_MEMBER_END: 'gbrain 팀원 종료 (키 일괄 폐기)',
    GBRAIN_MEMBER_KEY_CREATE: 'gbrain 팀원 키 발급',
    GBRAIN_MEMBER_KEY_REVOKE: 'gbrain 팀원 키 폐기',
    GBRAIN_MEMBER_KEY_REVEAL: 'gbrain 팀원 키 다시 보기',
    GBRAIN_MEMBER_KEY_LINK: 'gbrain 기존 토큰 팀원 연결',
    AI_CREDIT_ACCOUNT_CREATE: 'AI 크레딧 항목 추가',
    AI_CREDIT_ACCOUNT_UPDATE: 'AI 크레딧 항목 수정',
    AI_CREDIT_ACCOUNT_DELETE: 'AI 크레딧 항목 삭제',
    AI_CREDIT_BALANCE_RECORD: 'AI 크레딧 잔액 기록',
    AI_CREDIT_SESSION_UPLOAD: 'AI 크레딧 수집 세션 올리기',
    AI_CREDIT_SESSION_DELETE: 'AI 크레딧 수집 세션 삭제',
    AI_CREDIT_SESSION_LOGIN: 'AI 크레딧 다시 로그인',
    AI_CREDIT_COLLECT_RUN: 'AI 크레딧 지금 수집',
    SSH_KEY_ADD: 'SSH 키 등록',
    SSH_KEY_UPDATE: 'SSH 키 이름·용도 변경',
    SSH_KEY_DELETE: 'SSH 키 삭제',
    SSH_KEY_VAULT_DOWNLOAD: 'SSH 보관 비밀 키 받기',
    SSH_KEY_VAULT_REPLACE: 'SSH 보관 비밀 키 다시 잠그기',
  };

  // 카테고리 선택 시 행위 셀렉트를 해당 카테고리 것만으로 좁힌다
  var ACTIONS_BY_CATEGORY = {
    PALWORLD: ['SERVER_START', 'SERVER_STOP', 'SERVER_RESTART', 'SETTINGS_UPDATE',
               'BACKUP_CREATE', 'SERVER_UPDATE', 'SERVER_UPDATE_CHECK'],
    TTS: ['TTS_INSTALL', 'TTS_START', 'TTS_STOP', 'TTS_VOICE_ADD', 'TTS_VOICE_DELETE'],
    MODEL: ['MODEL_BENCHMARK', 'MODEL_DELETE', 'MODEL_DOWNLOAD', 'MODEL_DOWNLOAD_CANCEL',
             'BENCHMARK_CREATE', 'BENCHMARK_RESULT', 'OLLAMA_START', 'OLLAMA_STOP', 'OLLAMA_RESTART', 'OLLAMA_UNLOAD'],
    SYSTEM: [],
    WAKE_ON_LAN: ['WAKE_COMPUTER_CREATE', 'WAKE_COMPUTER_UPDATE', 'WAKE_COMPUTER_DELETE', 'WAKE_COMPUTER_WAKE'],
    SUNSHINE: ['SUNSHINE_START', 'SUNSHINE_STOP', 'SUNSHINE_RESTART',
               'SUNSHINE_PAIR', 'SUNSHINE_UNPAIR', 'SUNSHINE_SESSION_CLOSE'],
    CLAUDE_LOGIN: ['CLAUDE_CODE_REQUEST', 'CLAUDE_CODE_ISSUED', 'CLAUDE_CODE_VIEW',
      'CLAUDE_ACCOUNT_CREATE', 'CLAUDE_ACCOUNT_UPDATE', 'CLAUDE_ACCOUNT_DELETE', 'CLAUDE_ACCOUNT_TEST'],
    CONTROL_TOWER: ['CONTROL_SERVICE_UPDATE', 'CONTROL_SERVICE_CREATE', 'CONTROL_SERVICE_DELETE',
                    'CONTROL_PROJECT_UPDATE', 'CONTROL_PROJECT_CREATE', 'CONTROL_STATUS_PAGE_UPDATE',
                    'CONTROL_PROJECT_INVITE', 'CONTROL_PROJECT_ICON_UPDATE', 'CONTROL_PROJECT_ICON_DELETE',
                    'CONTROL_APP_ATTENTION_SOURCE_SAVE', 'CONTROL_APP_ATTENTION_SOURCE_DELETE',
                    'CONTROL_APP_ATTENTION_ITEM_OVERRIDE', 'CONTROL_APP_ATTENTION_SOURCE_TEST',
                    'CONTROL_EVENT_KIND_CREATE', 'CONTROL_EVENT_KIND_DELETE',
                    'CONTROL_EVENT_TOKEN_ISSUE', 'CONTROL_EVENT_TOKEN_REVOKE',
                    'CONTROL_DESTINATION_CREATE', 'CONTROL_DESTINATION_UPDATE',
                    'CONTROL_DESTINATION_DELETE', 'CONTROL_DESTINATION_TEST'],
    AI_DB: ['AI_DB_DATABASE_CREATE', 'AI_DB_DATABASE_DELETE', 'AI_DB_ROLE_CREATE',
            'AI_DB_ROLE_PASSWORD_RESET', 'AI_DB_ROLE_DELETE', 'AI_DB_GRANT', 'AI_DB_REVOKE',
            'AI_DB_GBRAIN_PREPARE', 'AI_DB_GBRAIN_READER_GRANT', 'AI_DB_GBRAIN_READER_REVOKE'],
    GBRAIN: ['GBRAIN_START', 'GBRAIN_STOP', 'GBRAIN_RESTART', 'GBRAIN_ADMIN_LOGIN',
             'GBRAIN_TOKEN_CREATE', 'GBRAIN_TOKEN_REVOKE', 'GBRAIN_TEAM_CREATE',
             'GBRAIN_MEMBER_CREATE', 'GBRAIN_MEMBER_UPDATE', 'GBRAIN_MEMBER_END', 'GBRAIN_MEMBER_KEY_CREATE',
             'GBRAIN_MEMBER_KEY_REVOKE', 'GBRAIN_MEMBER_KEY_REVEAL', 'GBRAIN_MEMBER_KEY_LINK'],
    AI_CREDIT: ['AI_CREDIT_ACCOUNT_CREATE', 'AI_CREDIT_ACCOUNT_UPDATE', 'AI_CREDIT_ACCOUNT_DELETE',
                'AI_CREDIT_BALANCE_RECORD', 'AI_CREDIT_SESSION_UPLOAD', 'AI_CREDIT_SESSION_DELETE',
                'AI_CREDIT_SESSION_LOGIN',
                'AI_CREDIT_COLLECT_RUN'],
    SSH_KEY: ['SSH_KEY_ADD', 'SSH_KEY_UPDATE', 'SSH_KEY_DELETE', 'SSH_KEY_VAULT_DOWNLOAD', 'SSH_KEY_VAULT_REPLACE'],
  };

  var KST_FMT = new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  });
  var KST_FULL = new Intl.DateTimeFormat('ko-KR', {
    timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  });

  var rowsEl = document.getElementById('audit-rows');
  var metaEl = document.getElementById('audit-meta');
  var countEl = document.getElementById('audit-count');
  var moreBtn = document.getElementById('audit-more');
  var lastId = null;     // 키셋 페이징 커서 (표시 중인 가장 오래된 id)
  var shownCount = 0;

  function filters() {
    return {
      category: document.getElementById('audit-category').value,
      action: document.getElementById('audit-action').value,
      success: document.getElementById('audit-success').value,
      search: document.getElementById('audit-search').value.trim(),
    };
  }

  function buildUrl(beforeId) {
    var f = filters();
    var params = new URLSearchParams({ limit: '100' });
    if (f.category) params.set('category', f.category);
    if (f.action) params.set('action', f.action);
    if (f.success) params.set('success', f.success);
    if (f.search) params.set('search', f.search);
    if (beforeId) params.set('before_id', String(beforeId));
    return API + '?' + params.toString();
  }

  function syncActionOptions() {
    var category = document.getElementById('audit-category').value;
    var actionEl = document.getElementById('audit-action');
    var keys = category ? (ACTIONS_BY_CATEGORY[category] || []) : Object.keys(ACTION_LABELS);
    actionEl.innerHTML = '<option value="">전체 행위</option>' + keys.map(function (k) {
      return '<option value="' + k + '">' + (ACTION_LABELS[k] || k) + '</option>';
    }).join('');
  }

  function actionLabel(row) {
    var label = ACTION_LABELS[row.action] || row.action;  // 미등록 action은 코드 원문
    var d = row.detail || {};
    var suffix = d.engine || d.name || d.voice_id || null;
    return suffix ? label + ' (' + suffix + ')' : label;
  }

  function detailHtml(detail) {
    if (detail && typeof detail === 'object' && detail.changed &&
        typeof detail.changed === 'object') {
      // 설정 diff는 key: from → to 목록으로
      var items = Object.keys(detail.changed).map(function (key) {
        var v = detail.changed[key] || {};
        var from = (v && typeof v === 'object') ? v.from : '';
        var to = (v && typeof v === 'object') ? v.to : v;
        return '<div class="font-mono text-xs">' + escapeHtml(key) + ': ' +
          escapeHtml(String(from)) + ' → ' + escapeHtml(String(to)) + '</div>';
      }).join('');
      var applied = detail.applied === false
        ? '<div class="text-xs opacity-60 mt-1">재시작/중지 시 적용 예정(pending)</div>' : '';
      return items + applied;
    }
    return '<pre class="text-xs whitespace-pre-wrap">' +
      escapeHtml(JSON.stringify(detail, null, 2)) + '</pre>';
  }

  function appendRows(rows) {
    rows.forEach(function (row) {
      var cat = CATEGORY_META[row.category] || { label: row.category, badge: 'badge-ghost' };
      var when = new Date(row.occurred_at);
      var tr = document.createElement('tr');
      var proxyTip = (row.proxy_chain && row.proxy_chain.length)
        ? '경유: ' + row.proxy_chain.join(' → ') : '';
      var uaTip = row.user_agent ? 'UA: ' + row.user_agent : '';
      var ipTitle = [proxyTip, uaTip].filter(Boolean).join('\n');
      tr.innerHTML =
        '<td class="whitespace-nowrap font-mono text-xs" title="' +
          escapeHtml(KST_FULL.format(when)) + '">' + escapeHtml(KST_FMT.format(when)) + '</td>' +
        '<td><span class="badge badge-sm ' + cat.badge + '">' + escapeHtml(cat.label) + '</span></td>' +
        '<td>' + escapeHtml(actionLabel(row)) + '</td>' +
        '<td class="font-mono text-xs" title="' + escapeHtml(ipTitle) + '">' +
          escapeHtml(row.client_ip || '-') +
          (ipTitle ? ' <i data-lucide="info" class="size-3 inline opacity-50"></i>' : '') + '</td>' +
        '<td>' + (row.success
          ? '<span class="badge badge-sm badge-success">성공</span>'
          : '<span class="badge badge-sm badge-error">실패</span>') + '</td>' +
        '<td class="text-right">' + (row.detail
          ? '<button type="button" class="btn btn-ghost btn-xs" data-role="toggle">상세</button>'
          : '') + '</td>';
      rowsEl.appendChild(tr);
      if (row.detail) {
        var detailTr = document.createElement('tr');
        detailTr.className = 'hidden';
        var td = document.createElement('td');
        td.colSpan = 6;
        td.className = 'bg-base-200';
        td.innerHTML = detailHtml(row.detail);
        detailTr.appendChild(td);
        rowsEl.appendChild(detailTr);
        tr.querySelector('[data-role="toggle"]').addEventListener('click', function () {
          detailTr.classList.toggle('hidden');
        });
        tr.classList.add('cursor-pointer');
        tr.addEventListener('click', function (e) {
          if (e.target.closest('button')) return;  // 버튼 클릭과 중복 토글 방지
          detailTr.classList.toggle('hidden');
        });
      }
      lastId = row.id;
      shownCount++;
    });
  }

  async function load(more) {
    var resp;
    try {
      resp = await apiFetch(buildUrl(more ? lastId : null));
    } catch (e) { return; /* 401은 apiFetch가 modal 처리 */ }
    var data = await resp.json();
    if (!more) { rowsEl.innerHTML = ''; lastId = null; shownCount = 0; }
    if (data.available === false) {
      metaEl.textContent = '';
      countEl.textContent = '';
      rowsEl.innerHTML = '<tr><td colspan="6" class="text-center opacity-60">' +
        '감사 DB에 연결할 수 없습니다: ' + escapeHtml(data.location || '') + '</td></tr>';
      moreBtn.classList.add('hidden');
      return;
    }
    appendRows(data.rows || []);
    if (!shownCount) {
      rowsEl.innerHTML = '<tr><td colspan="6" class="text-center opacity-60">' +
        '조건에 맞는 감사로그가 없습니다</td></tr>';
    }
    metaEl.textContent = data.location || '';
    countEl.textContent = shownCount ? shownCount + '건 표시' + (data.has_more ? ' (더 있음)' : '') : '';
    moreBtn.classList.toggle('hidden', !data.has_more);
    if (window.lucide) lucide.createIcons();
  }

  document.getElementById('audit-category').addEventListener('change', function () {
    syncActionOptions(); load(false);
  });
  document.getElementById('audit-action').addEventListener('change', function () { load(false); });
  document.getElementById('audit-success').addEventListener('change', function () { load(false); });
  document.getElementById('audit-search').addEventListener('change', function () { load(false); });
  document.getElementById('audit-refresh').addEventListener('click', function () { load(false); });
  moreBtn.addEventListener('click', function () { load(true); });

  setInterval(function () {
    // 페이징으로 과거를 보는 중이면 자동 새로고침이 목록을 리셋하지 않게 첫 페이지일 때만
    if (document.getElementById('audit-auto').checked && !document.hidden && shownCount <= 100) {
      load(false);
    }
  }, 10000);

  document.addEventListener('DOMContentLoaded', function () {
    syncActionOptions();
    load(false);
  });
})();
