/* 화면을 다시 열어도 서버에 저장된 실행 이력에서 진행 상태를 복원한다. */
(function () {
  const field = name => document.getElementById('service-' + name);
  const view = window.serviceBenchmarkView;
  const url = '../models/benchmark';
  const history = field('history');
  const results = field('results');
  const picker = field('models');
  const config = field('config');
  let installed = null;
  let running = null;
  let submitting = false;
  let selectedRun = null;
  let loading = false;
  let timer;
  let revision = 0;

  async function request(path, options) {
    const response = await window.apiFetch(path, { ...options, signal: AbortSignal.timeout(20000) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '상태 코드 ' + response.status);
    return data;
  }

  function selected() {
    return Array.from(picker.querySelectorAll('input:checked'), input => input.value);
  }

  function controls() {
    const all = config.querySelector('input[value="all"]').checked;
    field('picker').hidden = all;
    const count = all ? installed?.length : selected().length;
    config.disabled = submitting || !!running;
    field('start').disabled = !count;
    field('export').disabled = loading || !selectedRun;
    field('rerun').disabled = loading || config.disabled || !selectedRun?.models.length;
    if (!installed) field('count').textContent = '설치된 모델 목록을 새로고침하세요.';
    else if (!installed.length) field('count').textContent = '먼저 모델을 설치하세요.';
    else field('count').textContent = count
      ? count + '개 모델 · 문항당 ' + field('repeats').value + '회'
      : '평가할 모델을 선택하세요.';
  }

  document.addEventListener('models:installed', event => {
    installed = event.detail;
    const retained = new Set(selected());
    picker.replaceChildren();
    for (const { name } of installed || []) {
      const label = document.createElement('label');
      label.className = 'flex items-center gap-2 cursor-pointer text-xs break-all';
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.value = name;
      input.checked = retained.has(name);
      input.className = 'checkbox checkbox-primary checkbox-sm shrink-0';
      label.append(input, name);
      picker.append(label);
    }
    controls();
  });

  function progress() {
    const bar = field('progress');
    bar.hidden = !running;
    if (running) {
      bar.max = running.models.length || 1;
      bar.value = running.completed;
      field('progress-text').textContent = '평가 중 · ' + running.completed + ' / ' + running.models.length + '개 완료';
    } else {
      field('progress-text').textContent = '';
    }
  }

  function render(run) {
    // 진행 중 추가 결과가 도착해도 읽고 있던 원문은 펼친 상태를 유지한다.
    const opened = new Set(Array.from(results.querySelectorAll('details[open]'), item => item.dataset.key));
    results.innerHTML = view.detail(run);
    results.querySelectorAll('details').forEach(item => { item.open = opened.has(item.dataset.key); });
  }

  async function refresh(preferred = history.value) {
    clearTimeout(timer);
    const current = ++revision;
    // 이력을 바꾼 직후 이전 조건으로 재실행하는 경합을 막는다.
    loading = true;
    field('export').disabled = true;
    field('rerun').disabled = true;
    field('error').textContent = '';
    try {
      const { runs } = await request(url);
      if (current !== revision) return;
      running = runs.find(run => run.status === 'running');
      progress();
      history.replaceChildren(...runs.map(run => new Option(view.historyLabel(run), run.id)));
      history.disabled = !runs.length;
      if (!runs.length) {
        history.add(new Option('아직 실행 이력이 없습니다.', ''));
        selectedRun = null;
        results.replaceChildren();
        return;
      }
      if (runs.some(run => String(run.id) === String(preferred))) history.value = String(preferred);
      const record = runs[history.selectedIndex];
      const same = selectedRun && String(selectedRun.id) === history.value;
      if (same && selectedRun.status === record.status && selectedRun.completed === record.completed) return;
      if (!same) {
        selectedRun = null;
        field('rerun').disabled = true;
        results.textContent = '상세 결과를 불러오는 중입니다.';
      }
      const detail = await request(url + '/' + encodeURIComponent(history.value));
      if (current !== revision) return;
      render(detail);
      selectedRun = detail;
    } catch (err) {
      if (current !== revision) return;
      field('error').textContent = '조회하지 못했습니다. 이력을 새로고침하세요. ' + err.message;
      if (!selectedRun || String(selectedRun.id) !== history.value) {
        selectedRun = null;
        results.replaceChildren();
      }
      if (!history.value) history.replaceChildren(new Option('이력 조회 실패', ''));
    } finally {
      if (current === revision) {
        loading = false;
        controls();
        if (running) timer = setTimeout(() => refresh(), 4000);
      }
    }
  }

  async function start(models, repeats) {
    if (submitting || running || models?.length === 0) return;
    submitting = true;
    history.disabled = true;
    field('refresh').disabled = true;
    controls();
    clearTimeout(timer);
    ++revision;
    field('error').textContent = '';
    field('progress-text').textContent = '실행을 요청하는 중입니다.';
    try {
      const { id } = await request(url, { method: 'POST', body: JSON.stringify({ models, repeats }) });
      await refresh(id);
    } catch (err) {
      // 요청이 서버까지 전달됐을 수 있으므로 자동 재실행하지 않는다.
      await refresh();
      field('error').textContent = '실행 요청을 확인하지 못했습니다. ' + err.message + ' 실행 이력을 확인하세요.';
    } finally {
      submitting = false;
      field('refresh').disabled = false;
      history.disabled = !history.value;
      controls();
      progress();
    }
  }

  // 화면에서 본 시점의 결과를 내려받아 실행 중에도 측정 근거를 보존한다.
  field('export').addEventListener('click', () => {
    if (!selectedRun || loading) return;
    const link = document.createElement('a');
    const data = new Blob([JSON.stringify(selectedRun, null, 2)], { type: 'application/json' });
    link.href = URL.createObjectURL(data);
    link.download = 'benchmark-' + selectedRun.id + '.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  });

  config.addEventListener('change', controls);
  field('start').addEventListener('click', () => {
    const models = field('picker').hidden ? undefined : selected();
    start(models, Number(field('repeats').value));
  });
  field('rerun').addEventListener('click', () => start(selectedRun.models, selectedRun.repeats));
  field('refresh').addEventListener('click', () => refresh());
  history.addEventListener('change', () => refresh());
  document.addEventListener('DOMContentLoaded', () => refresh());
})();
