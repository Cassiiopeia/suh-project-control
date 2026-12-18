/* 모델 응답과 오류에는 임의의 HTML이 섞일 수 있어 문자열을 표시할 때마다 이스케이프한다. */
window.serviceBenchmarkView = (function () {
  const html = window.escapeHtml;
  const states = { running: '실행 중', done: '완료', interrupted: '중단', failed: '실패' };
  const judgments = {
    pass: ['자동 통과', 'badge-success'],
    review: ['검토 필요', 'badge-warning'],
    fail: ['실패', 'badge-error'],
  };

  function number(value, unit = '') {
    return Number.isFinite(value) ? value.toLocaleString('ko-KR', { maximumFractionDigits: 2 }) + unit : '—';
  }

  function historyLabel(run) {
    const date = new Date(run.created_at);
    const time = Number.isNaN(date.valueOf()) ? run.created_at : date.toLocaleString('ko-KR');
    return time + ' · ' + (states[run.status] || '알 수 없음')
      + ' · ' + run.models.length + '개 × ' + run.repeats + '회';
  }

  function raw(value) {
    const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
    return '<pre class="whitespace-pre-wrap break-all text-xs p-3 rounded-lg bg-base-200 max-h-72 overflow-auto">'
      + html(text || '응답 없음') + '</pre>';
  }

  function error(value) {
    return value ? '<p class="text-error text-sm break-all">' + html(value) + '</p>' : '';
  }

  function measurements(run) {
    const metrics = [
      '첫 응답 ' + number(run.ttft_ms, ' ms'),
      '전체 ' + number(run.total_ms, ' ms'),
      '생성 ' + number(run.tps, ' tok/s'),
    ];
    return metrics.join(' · ');
  }

  function attempt(run, index) {
    return '<div class="space-y-1"><p class="text-xs tabular-nums">'
      + (index + 1) + '회 · ' + measurements(run) + '</p>' + error(run.error)
      + raw(run.response) + '</div>';
  }

  function testCase(item) {
    const badge = item.passed
      ? '<span class="badge badge-sm badge-success">통과</span>'
      : '<span class="badge badge-sm badge-error">미통과</span>';
    return '<div class="space-y-2 border-t border-base-300 pt-3">'
      + '<h4 class="font-semibold break-all">' + html(item.name) + ' ' + badge + '</h4>'
      + (item.reason ? '<p class="text-sm break-all">' + html(item.reason) + '</p>' : '')
      + (item.median ? '<p class="text-xs">중앙값 · ' + measurements(item.median) + '</p>' : '')
      + (item.prompt ? raw({ 입력: item.prompt, 기대값: item.expected, 기준: item.limits }) : '')
      + (item.runs || []).map(attempt).join('') + '</div>';
  }

  function result(item, index) {
    const [label, color] = judgments[item.status] || ['미판정', 'badge-ghost'];
    const cases = item.cases || [];
    const passed = cases.filter(entry => entry.passed).length;
    return '<details class="rounded-xl border border-base-300 p-3" data-key="model-' + index + '">'
      + '<summary class="cursor-pointer"><span class="font-semibold break-all">' + html(item.model)
      + '</span> <span class="badge badge-sm ' + color + '">' + label + '</span>'
      + '<span class="block mt-1 text-xs opacity-80">문항 ' + passed + '/' + cases.length
      + ' 통과 · 로드 ' + number(item.load_ms, ' ms') + ' · GPU 적재 ' + number(item.gpu_percent, '%')
      + ' · 측정값 및 원문 보기</span></summary>'
      + '<div class="space-y-3 pt-3">' + error(item.error) + error(item.gpu_warning)
      + '<p class="text-xs">예열 ' + number(item.warmup_ms, ' ms') + ' · VRAM ' + number(item.vram_bytes / 1048576, ' MiB') + '</p>'
      + (item.digest ? '<p class="font-mono text-xs break-all">Digest ' + html(item.digest) + '</p>' : '')
      + cases.map(testCase).join('') + '</div></details>';
  }

  function detail(run) {
    const items = run.results || [];
    const counts = Object.entries(judgments).map(([key, value]) =>
      value[0] + ' ' + items.filter(item => item.status === key).length + '개');
    const summary = '<p class="text-sm font-semibold">' + counts.join(' · ') + '</p>';
    return error(run.error)
      + (run.status === 'interrupted' ? '<p>평가가 중단됐습니다. 같은 조건으로 다시 실행할 수 있습니다.</p>' : '')
      + (items.length ? summary + '<p class="text-sm">수동 판정 필요 · 원문에서 의미 누락, 잘못된 안내, 어색한 표현을 확인하세요.</p>'
        : '<p class="text-sm">' + (run.status === 'running' ? '첫 모델 결과를 기다리는 중입니다.' : '저장된 결과가 없습니다.') + '</p>')
      + '<details data-key="environment"><summary class="text-sm cursor-pointer">평가 대상 및 실행 환경</summary>'
      + raw({ 모델: run.models, 반복: run.repeats, 환경: run.environment }) + '</details>'
      + items.map(result).join('');
  }

  return { historyLabel, detail };
})();
