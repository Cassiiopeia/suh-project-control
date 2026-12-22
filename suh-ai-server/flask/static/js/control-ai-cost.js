/* 관제소 서비스별 AI 비용 카드: 표준 ai.* 항목 > 원화(USD) 비용·호출·실패율·월 예산 비율·30일 막대 + 합계 */
(function () {
  // 앱이 보내는 표준 key 4개: 오늘·이번 달 추정 비용(USD), 오늘 호출 수, 오늘 실패율(%)
  const COST_TODAY_KEY = 'ai.cost_today';
  const COST_MONTH_KEY = 'ai.cost_month';
  const CALLS_TODAY_KEY = 'ai.calls_today';
  const FAILURE_RATE_KEY = 'ai.failure_rate';
  // 표시용 환율 가정 (USD 1 = 원)
  const USD_TO_KRW = 1450;
  const createElement = window.ControlFormat.createElement;

  function itemOf(project, key) {
    return project.items.find(function (candidate) { return candidate.key === key && typeof candidate.value === 'number'; });
  }
  function valueOf(project, key) { const item = itemOf(project, key); return item ? item.value : null; }

  function formatKrw(usd) { return Math.round(usd * USD_TO_KRW).toLocaleString('ko-KR') + '원'; }

  // 원화를 크게, USD 는 옆에 작게
  function createMoney(label, usd) {
    const box = createElement('div', '');
    box.appendChild(createElement('div', 'text-xs opacity-60', label));
    const line = createElement('div', 'flex items-baseline gap-1 flex-wrap');
    line.appendChild(createElement('span', 'text-lg font-semibold', usd === null ? '-' : formatKrw(usd)));
    if (usd !== null) line.appendChild(createElement('span', 'text-xs opacity-60', '$' + usd.toFixed(2)));
    box.appendChild(line);
    return box;
  }

  function createBudget(monthItem) {
    const box = createElement('div', 'mt-2');
    const percent = monthItem.value / monthItem.limit * 100;
    box.appendChild(createElement('div', 'text-xs', '월 한도 $' + monthItem.limit + ' 중 ' + percent.toFixed(0) + '% 사용'));
    const bar = createElement('progress', 'progress w-full ' + (percent >= 80 ? 'progress-warning' : 'progress-primary'));
    bar.value = Math.min(percent, 100);
    bar.max = 100;
    box.appendChild(bar);
    return box;
  }

  function createTrend(days) {
    const peak = Math.max.apply(null, days.map(function (day) { return day.usd; }));
    // 높이·정렬은 인라인 (빌드된 CSS 에 없는 클래스는 적용되지 않음)
    const chart = createElement('div', 'mt-2');
    chart.style.cssText = 'display:flex;align-items:flex-end;gap:1px;height:40px';
    days.forEach(function (day) {
      const bar = createElement('div', '');
      bar.style.cssText = 'flex:1;border-radius:2px;background:' + (day.usd > 0 ? 'var(--color-primary, #6366f1)' : 'rgba(128,128,128,0.35)');
      bar.style.height = day.usd > 0 ? Math.max(3, day.usd / peak * 40) + 'px' : '2px';
      bar.title = day.date + ' ' + formatKrw(day.usd) + ' ($' + day.usd.toFixed(2) + ')';
      chart.appendChild(bar);
    });
    return chart;
  }

  function createCard(row, days) {
    const card = createElement('div', 'border border-base-300 rounded-box p-3 min-w-0');
    card.appendChild(createElement('div', 'font-medium', row.name));
    const money = createElement('div', 'grid grid-cols-2 gap-2 mt-1');
    money.appendChild(createMoney('오늘', row.today));
    money.appendChild(createMoney('이번 달', row.month));
    card.appendChild(money);
    const counts = '오늘 호출 ' + (row.calls === null ? '-' : row.calls.toLocaleString('ko-KR')) +
      ' · 실패율 ' + (row.failureRate === null ? '-' : row.failureRate.toFixed(1) + '%');
    card.appendChild(createElement('div', 'text-xs opacity-70 mt-1', counts));
    if (row.month === null) card.appendChild(createElement('div', 'text-xs opacity-60', '비용 모름: 이 서비스는 토큰 기록이 없어 비용을 보내지 않아요'));
    if (row.monthItem && row.monthItem.limit) card.appendChild(createBudget(row.monthItem));
    if (days) card.appendChild(createTrend(days));
    return card;
  }

  function sumOf(rows, field) {
    return rows.reduce(function (total, row) { return total + (row[field] || 0); }, 0);
  }

  function render(board) {
    const box = document.getElementById('control-ai-cost');
    if (!box) return;
    const rows = board.projects.map(function (project) {
      return { id: project.id, name: project.name, today: valueOf(project, COST_TODAY_KEY),
        month: valueOf(project, COST_MONTH_KEY), monthItem: itemOf(project, COST_MONTH_KEY),
        calls: valueOf(project, CALLS_TODAY_KEY), failureRate: valueOf(project, FAILURE_RATE_KEY) };
    }).filter(function (row) { return row.today !== null || row.month !== null || row.calls !== null; });
    box.hidden = !rows.length;
    const cards = document.getElementById('control-ai-cost-cards');
    cards.replaceChildren();
    if (!rows.length) return;
    rows.sort(function (left, right) { return (right.month || 0) - (left.month || 0); });
    rows.forEach(function (row) { cards.appendChild(createCard(row, (board.ai_cost_daily || {})[row.id])); });
    document.getElementById('control-ai-cost-total').textContent = '합계 · 오늘 ' + formatKrw(sumOf(rows, 'today')) +
      ' · 이번 달 ' + formatKrw(sumOf(rows, 'month')) + ' ($' + sumOf(rows, 'month').toFixed(2) + ')';
  }

  window.ControlAiCost = { render: render };
})();
