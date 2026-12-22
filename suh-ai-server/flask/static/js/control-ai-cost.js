/* 관제소 현황 탭 서비스별 AI 비용 표: 확인할 일 스냅샷의 표준 ai.* 항목 > 서비스 줄 + 합계 (값이 하나도 없으면 숨김) */
(function () {
  // 앱이 보내는 표준 key 4개: 오늘·이번 달 추정 비용(USD), 오늘 호출 수, 오늘 실패율(%)
  const COST_TODAY_KEY = 'ai.cost_today';
  const COST_MONTH_KEY = 'ai.cost_month';
  const CALLS_TODAY_KEY = 'ai.calls_today';
  const FAILURE_RATE_KEY = 'ai.failure_rate';
  const createElement = window.ControlFormat.createElement;

  function valueOf(project, key) {
    const item = project.items.find(function (candidate) { return candidate.key === key; });
    return item && typeof item.value === 'number' ? item.value : null;
  }

  function formatUsd(value) { return value === null ? '-' : '$' + value.toFixed(2); }
  function formatCount(value) { return value === null ? '-' : value.toLocaleString('ko-KR'); }
  function formatPercent(value) { return value === null ? '-' : value.toFixed(1) + '%'; }

  function createRow(cells, rowClass) {
    const row = createElement('tr', rowClass || '');
    cells.forEach(function (text, index) {
      row.appendChild(createElement('td', index ? 'text-right font-mono' : 'font-medium', text));
    });
    return row;
  }

  function sumOf(rows, field) {
    return rows.reduce(function (total, row) { return total + (row[field] || 0); }, 0);
  }

  function render(board) {
    const box = document.getElementById('control-ai-cost');
    if (!box) return;
    const rows = board.projects.map(function (project) {
      return { name: project.name, today: valueOf(project, COST_TODAY_KEY), month: valueOf(project, COST_MONTH_KEY),
        calls: valueOf(project, CALLS_TODAY_KEY), failureRate: valueOf(project, FAILURE_RATE_KEY) };
    }).filter(function (row) { return row.today !== null || row.month !== null; });
    box.hidden = !rows.length;
    const body = box.querySelector('tbody');
    body.replaceChildren();
    if (!rows.length) return;
    rows.sort(function (left, right) { return (right.month || 0) - (left.month || 0); });
    rows.forEach(function (row) {
      body.appendChild(createRow([row.name, formatUsd(row.today), formatUsd(row.month), formatCount(row.calls),
        formatPercent(row.failureRate)]));
    });
    body.appendChild(createRow(['합계', formatUsd(sumOf(rows, 'today')), formatUsd(sumOf(rows, 'month')),
      formatCount(sumOf(rows, 'calls')), ''], 'font-semibold border-t-2 border-base-300'));
  }

  window.ControlAiCost = { render: render };
})();
