/* 한 번만 보이는 비밀값 창 (#235, #234): 복사하기 전에 닫거나 새로고침하면 다시 물음
   대상: 토큰 발급 결과, 팀 브레인 만들기 결과(새 쓰기 계정 비밀번호). 다시 볼 수 있는 팀원 키 창은 대상 아님 */
(function () {
  const UNCOPIED_KEY = 'isSecretUncopied';

  function arm(dialog) { dialog.dataset[UNCOPIED_KEY] = 'true'; }

  function release(dialog) { if (dialog) delete dialog.dataset[UNCOPIED_KEY]; }

  function isArmed(dialog) { return dialog.dataset[UNCOPIED_KEY] === 'true'; }

  // 닫기 시도(닫기 버튼·Esc) > 복사 전이면 확인 창, 확인하면 닫음
  async function confirmClose(dialog, event) {
    if (!isArmed(dialog)) return;
    event.preventDefault();
    const isConfirmed = await window.gbrainPage.confirmDanger({
      title: '아직 복사하지 않았어요',
      message: '이 값은 지금만 볼 수 있어요. 닫으면 다시 볼 수 없어요.',
      confirmLabel: '복사 안 하고 닫기',
    });
    if (!isConfirmed) return;
    release(dialog);
    dialog.close();
  }

  function guard(dialog) {
    dialog.addEventListener('cancel', function (event) { confirmClose(dialog, event); });
    dialog.querySelectorAll('form[method="dialog"] button').forEach(function (button) {
      button.addEventListener('click', function (event) { confirmClose(dialog, event); });
    });
    // 직접 선택해 Ctrl+C 로 복사한 경우 포함
    dialog.addEventListener('copy', function () { release(dialog); });
    dialog.addEventListener('close', function () { release(dialog); });
  }

  window.gbrainSecretGuard = { arm: arm, release: release };

  document.addEventListener('DOMContentLoaded', function () {
    const dialogs = ['token-secret-modal', 'team-result-modal'].map(window.gbrainPage.getElement);
    dialogs.forEach(guard);
    window.addEventListener('beforeunload', function (event) {
      if (!dialogs.some(function (dialog) { return dialog.open && isArmed(dialog); })) return;
      event.preventDefault();
      event.returnValue = '';
    });
  });
})();
