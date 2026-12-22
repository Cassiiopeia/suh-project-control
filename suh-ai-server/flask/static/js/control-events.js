/* 관제소 최근 이벤트 목록: 묶음 1줄(심각도·서비스·제목·횟수·해결 여부), 펼치면 내용·원본 위치·해결 버튼 */
(function () {
  const KIND_LABELS = { report: '신고', error: '장애', deploy: '배포', status: '상태', info: '알림' };
  const SEVERITY_BADGES = { critical: ['심각', 'badge-error'], warning: ['주의', 'badge-warning'], info: ['정보', 'badge-info'] };
  // 제목 앞머리가 [시험]·[테스트] 면 시험 배지로 분리
  const TEST_PREFIX = /^\s*(\[[^\]]*\]\s*)?\[(시험|테스트)\]\s*/;
  const createElement = window.ControlFormat.createElement;
  // 30초 폴링으로 다시 그려도 펼친 줄은 유지
  const openIds = new Set();

  function createBadge(text, style) { return createElement('span', 'badge badge-sm whitespace-nowrap ' + style, text); }

  function createSummary(event, projectName) {
    const summary = createElement('summary', 'cursor-pointer py-3 flex flex-col gap-1');
    const isTest = event.title !== null && TEST_PREFIX.test(event.title);
    const badges = createElement('div', 'flex flex-wrap items-center gap-1');
    if (isTest) badges.appendChild(createBadge('시험', 'badge-outline'));
    const severity = SEVERITY_BADGES[event.severity];
    if (event.is_recovery) badges.appendChild(createBadge('회복', 'badge-success'));
    else if (severity) badges.appendChild(createBadge(severity[0], severity[1]));
    // 회복은 '장애'·해결 여부 배지 없이 '회복'만
    if (!event.is_recovery) badges.appendChild(createBadge(KIND_LABELS[event.kind] || event.kind, 'badge-ghost'));
    if (event.repeat_count > 1) badges.appendChild(createBadge('×' + event.repeat_count, 'badge-neutral'));
    if (!event.is_recovery) badges.appendChild(createBadge(event.is_auto_resolved ? '자동 해결됨' : event.is_resolved ? '해결됨' : '미해결', event.is_resolved ? 'badge-success badge-outline' : 'badge-warning badge-outline'));
    summary.appendChild(badges);
    // 서비스 이름은 아랫줄에 있으므로 제목 앞 [프로젝트] 머리말은 뺌
    const title = event.title === null ? '제목 저장 전에 받은 이벤트'
      : event.title.replace(TEST_PREFIX, '').replace('[' + event.project_id + '] ', '');
    summary.appendChild(createElement('div', 'font-medium break-words' + (event.is_resolved ? ' opacity-60' : ''), title));
    // 일부만 회복한 경우의 안내 (회복 줄과 남은 문제 줄)
    if (event.progress_text) summary.appendChild(createElement('div', 'text-xs text-warning', event.progress_text));
    summary.appendChild(createElement('div', 'text-xs opacity-60', projectName + ' · ' + window.ControlFormat.formatDateTime(event.created_at)));
    return summary;
  }

  function createDetail(event, projectName, onResolveChange) {
    const detail = createElement('div', 'pb-3 text-sm space-y-2');
    detail.appendChild(createElement('p', 'whitespace-pre-wrap break-words', event.body || '저장된 내용이 없습니다.'));
    detail.appendChild(createElement('p', 'text-xs opacity-60', '보낸 곳: ' + projectName + ' 서버 > 관제소 /control/events'));
    const actions = createElement('div', 'flex flex-wrap gap-2');
    if (event.link_url && /^https:\/\//.test(event.link_url)) {
      const link = createElement('a', 'btn btn-outline btn-xs', '원본 화면 열기');
      link.href = event.link_url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      actions.appendChild(link);
    }
    const button = createElement('button', 'btn btn-outline btn-xs', event.is_resolved ? '다시 열기' : '해결로 표시');
    button.addEventListener('click', function () {
      button.disabled = true;
      onResolveChange(event.id, !event.is_resolved);
    });
    // 자동 해결은 저장값이 아니라 다시 열 수 없음
    if (!event.is_recovery && !event.is_auto_resolved) actions.appendChild(button);
    detail.appendChild(actions);
    return detail;
  }

  function render(overview, onResolveChange) {
    const list = document.getElementById('control-event-list');
    if (!list) return;
    list.replaceChildren();
    if (!overview.events.length) {
      list.appendChild(createElement('p', 'opacity-60 text-sm', '접수된 이벤트가 없습니다'));
      return;
    }
    const projectNames = new Map(overview.projects.map(function (project) { return [project.id, project.name]; }));
    overview.events.forEach(function (event) {
      const projectName = projectNames.get(event.project_id) || event.project_id;
      const item = document.createElement('details');
      item.open = openIds.has(event.id);
      item.addEventListener('toggle', function () {
        if (item.open) openIds.add(event.id); else openIds.delete(event.id);
      });
      item.appendChild(createSummary(event, projectName));
      item.appendChild(createDetail(event, projectName, onResolveChange));
      list.appendChild(item);
    });
  }

  window.ControlEvents = { render: render };
})();
