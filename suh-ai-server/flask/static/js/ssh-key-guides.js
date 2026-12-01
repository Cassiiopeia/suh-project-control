/* 받은 비밀 키 설치 안내 (#238): 운영체제 3개(macOS, Windows, Linux)별 놓을 곳 > 권한 > 접속 확인
   단계마다 { 설명, 명령 } 을 만들어 #ssh-key-guide-steps 에 그림 */
(function () {
  function buildSteps(operatingSystem, fileName, settings) {
    const target = settings.user + '@' + settings.host;
    if (operatingSystem === 'windows') {
      const keyPath = '$env:USERPROFILE\\.ssh\\' + fileName;
      return [
        { text: 'PowerShell 을 열고 받은 파일을 .ssh 폴더로 옮겨요.',
          command: 'New-Item -ItemType Directory -Force $env:USERPROFILE\\.ssh | Out-Null\n' +
            'Move-Item $env:USERPROFILE\\Downloads\\' + fileName + ' ' + keyPath },
        { text: '나만 읽을 수 있게 권한을 바꿔요. (다른 계정이 읽을 수 있으면 ssh 가 키를 쓰지 않아요)',
          command: 'icacls ' + keyPath + ' /inheritance:r /grant:r "$($env:USERNAME):R"' },
        { text: '접속해 봐요.', command: 'ssh -i ' + keyPath + ' -p ' + settings.port + ' ' + target },
        { text: '파일에 암호를 걸고 싶으면 아래를 실행해요. (선택)', command: 'ssh-keygen -p -f ' + keyPath },
      ];
    }
    const keyPath = '~/.ssh/' + fileName;
    const downloadFolder = operatingSystem === 'mac' ? '~/Downloads/' : '~/Downloads/ (받은 폴더)';
    return [
      { text: '터미널을 열고 받은 파일을 .ssh 폴더로 옮겨요. 받은 곳: ' + downloadFolder,
        command: 'mkdir -p ~/.ssh && chmod 700 ~/.ssh\nmv ~/Downloads/' + fileName + ' ' + keyPath },
      { text: '나만 읽을 수 있게 권한을 바꿔요. (다른 사람이 읽을 수 있으면 ssh 가 키를 쓰지 않아요)',
        command: 'chmod 600 ' + keyPath },
      { text: '접속해 봐요.', command: 'ssh -i ' + keyPath + ' -p ' + settings.port + ' ' + target },
      { text: '파일에 암호를 걸고 싶으면 아래를 실행해요. (선택)', command: 'ssh-keygen -p -f ' + keyPath },
    ];
  }

  function renderSteps(container, steps) {
    container.innerHTML = '';
    steps.forEach(function (step) {
      const item = document.createElement('li');
      const description = document.createElement('div');
      description.textContent = step.text;
      const block = document.createElement('div');
      block.className = 'join w-full mt-1';
      const code = document.createElement('pre');
      code.className = 'join-item bg-base-200 rounded-l-lg p-2 text-xs overflow-x-auto flex-1';
      code.textContent = step.command;
      const copyButton = document.createElement('button');
      copyButton.type = 'button';
      copyButton.className = 'join-item btn btn-sm h-auto';
      copyButton.textContent = '복사';
      copyButton.addEventListener('click', function () {
        navigator.clipboard.writeText(step.command).then(function () { window.showToast('복사했어요', 'success'); });
      });
      block.append(code, copyButton);
      item.append(description, block);
      container.appendChild(item);
    });
  }

  // 탭 전환 연결 + 첫 화면(macOS) 그리기
  function showGuide(fileName, settings) {
    const container = document.getElementById('ssh-key-guide-steps');
    const tabs = document.querySelectorAll('#ssh-key-guide-tabs [data-guide-os]');
    function select(operatingSystem) {
      tabs.forEach(function (tab) { tab.classList.toggle('tab-active', tab.dataset.guideOs === operatingSystem); });
      renderSteps(container, buildSteps(operatingSystem, fileName, settings));
    }
    tabs.forEach(function (tab) { tab.onclick = function () { select(tab.dataset.guideOs); }; });
    select(navigator.platform && navigator.platform.indexOf('Win') === 0 ? 'windows' : 'mac');
  }

  window.sshKeyGuides = { showGuide: showGuide, buildSteps: buildSteps };
})();
