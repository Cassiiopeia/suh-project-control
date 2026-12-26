/* 팀 브레인 만들기 진행 (#234): 팀 브레인 카드 안 단계 목록. 창을 닫거나 새로고침해도 이어 봄
   API: ../gbrain/teams/create-job (GET 지금 작업), POST ../gbrain/teams/create-job/{id}/ack (결과 확인 = 비번 지움) */
(function () {
  const { getElement, readResponseBody, describeFailure } = window.gbrainPage;
  const API = '../gbrain/teams/create-job';
  const POLL_MILLISECONDS = 2000;

  let currentJob = null;
  let pollTimer = null;
  // 이 화면에서 끝나는 것을 지켜본 작업 (결과 창을 저절로 여는 대상)
  let watchedJobId = null;

  async function loadJob() {
    clearTimeout(pollTimer);
    try {
      const response = await apiFetch(API + '?t=' + Date.now());
      const responseBody = await readResponseBody(response);
      if (!response.ok) throw new Error(describeFailure(responseBody, '만들기 진행을 불러오지 못했어요'));
      showJob(responseBody.job);
    } catch (error) {
      // 잠깐 끊겨도 진행 중이면 계속 확인
      if (currentJob && currentJob.state === 'running') pollTimer = setTimeout(loadJob, POLL_MILLISECONDS);
    }
  }

  function showJob(job) {
    currentJob = job;
    render();
    if (!job) return;
    if (job.state === 'running') {
      watchedJobId = job.id;
      pollTimer = setTimeout(loadJob, POLL_MILLISECONDS);
      return;
    }
    if (watchedJobId !== job.id) return;
    watchedJobId = null;
    const isSucceeded = job.state === 'succeeded';
    showToast(escapeHtml(job.project) + (isSucceeded ? ' 팀 브레인을 만들었어요' : ' 팀 브레인을 만들지 못했어요'),
      isSucceeded ? 'success' : 'error');
    // 다른 창을 보고 있으면 방해하지 않고 "결과 보기"로 둠
    if (!document.querySelector('dialog[open]') && (isSucceeded || findWriterSecret(job))) openResult();
    document.dispatchEvent(new CustomEvent('gbrain-team-job-finished'));
  }

  function findWriterSecret(job) {
    const body = job.result || job.error || {};
    return body.writer_secret;
  }

  function toStepState(job, stepName) {
    if (job.state === 'succeeded') return 'done';
    const currentIndex = job.step_order.indexOf(job.current_step);
    const stepIndex = job.step_order.indexOf(stepName);
    if (stepIndex < currentIndex) return 'done';
    if (stepIndex > currentIndex) return 'waiting';
    return job.state === 'failed' ? 'failed' : 'running';
  }

  const STEP_STATE_MARKS = {
    done: '<span class="text-success">✓</span>',
    running: '<span class="loading loading-spinner loading-xs"></span>',
    failed: '<span class="text-error">✕</span>',
    waiting: '<span class="opacity-40">○</span>',
  };

  function render() {
    const panel = getElement('team-create-progress');
    panel.hidden = !currentJob;
    // 서버가 409 로 거절하는 조건과 같음 (진행 중, 확인 안 한 비번)
    const createButton = getElement('team-create-open');
    const hasUnconfirmedSecret = !!currentJob && !!findWriterSecret(currentJob);
    createButton.disabled = hasUnconfirmedSecret || (!!currentJob && currentJob.state === 'running');
    createButton.title = hasUnconfirmedSecret ? '먼저 결과를 확인해 주세요' : '';
    if (!currentJob) return;
    const job = currentJob;
    const titles = { running: ' 팀 브레인을 만드는 중이에요', succeeded: ' 팀 브레인을 만들었어요', failed: ' 팀 브레인을 만들다 멈췄어요' };
    getElement('team-progress-title').textContent = job.project + titles[job.state];
    getElement('team-progress-elapsed').textContent = job.elapsed_seconds + '초';
    getElement('team-progress-steps').innerHTML = job.step_order.map(function (stepName) {
      const state = toStepState(job, stepName);
      return '<li class="flex items-center gap-1' + (state === 'waiting' ? ' opacity-50' : '') + '">' + STEP_STATE_MARKS[state] +
        '<span>' + escapeHtml(window.gbrainTeamStepLabels[stepName] || stepName) + '</span></li>';
    }).join('');
    const errorText = getElement('team-progress-error');
    errorText.hidden = job.state !== 'failed';
    errorText.textContent = job.state === 'failed' ? describeFailure(job.error || {}, '팀 브레인을 만들지 못했어요') : '';
    const isFinished = job.state !== 'running';
    getElement('team-progress-result').hidden = !(isFinished && (job.state === 'succeeded' || findWriterSecret(job)));
    getElement('team-progress-dismiss').hidden = !isFinished || !!findWriterSecret(job);
  }

  function openResult() {
    const job = currentJob;
    const isPartialFailure = job.state === 'failed';
    window.gbrainTeamResult.open(isPartialFailure ? job.error : job.result, isPartialFailure);
    // 창을 닫으면 확인한 것 (비번이 있으면 복사 전 닫기는 secret guard 가 한 번 더 물음)
    getElement('team-result-modal').addEventListener('close', function () { acknowledge(job.id); }, { once: true });
  }

  async function acknowledge(jobId) {
    try {
      await apiFetch(API + '/' + encodeURIComponent(jobId) + '/ack', { method: 'POST', body: '{}' });
    } finally {
      loadJob();
    }
  }

  window.gbrainTeamCreateProgress = { show: showJob };

  document.addEventListener('DOMContentLoaded', function () {
    getElement('team-progress-result').addEventListener('click', openResult);
    getElement('team-progress-dismiss').addEventListener('click', function () { acknowledge(currentJob.id); });
    loadJob();
  });
})();
