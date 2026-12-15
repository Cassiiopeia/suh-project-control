"""gbrain 결과 창 복사 (#235): clipboard 거부 시 칸 선택 + execCommand 로 다시 시도, 그래도 안 되면 칸을 선택해 두고 Ctrl+C 안내
node 가 없으면 건너뜀"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

CHECK_SCRIPT = Path(__file__).resolve().parent / 'js' / 'gbrain_copy_fallback_check.js'

pytestmark = pytest.mark.skipif(not shutil.which('node'), reason='node 없음')


@pytest.fixture(scope='module')
def check_result():
    completed = subprocess.run(['node', str(CHECK_SCRIPT)], capture_output=True, text=True, encoding='utf-8',
                               timeout=60)
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


def test_clipboard_가_되면_그것으로_끝낸다(check_result):
    case = check_result['clipboardAllowed']
    assert case['method'] == 'clipboard'
    assert case['toastTypes'] == ['success']
    assert case['execCommandCalls'] == 0


def test_clipboard_가_거부되면_칸_선택_후_execCommand_로_다시_시도한다(check_result):
    case = check_result['clipboardRejectedSelectionWorks']
    assert case['method'] == 'selection'
    assert case['toastTypes'] == ['success']
    assert case['execCommandCalls'] == 1
    assert case['isFieldSelected'] is True


def test_둘_다_안_되면_칸을_선택해_두고_Ctrl_C_를_안내한다(check_result):
    case = check_result['clipboardRejectedSelectionFails']
    assert case['method'] == 'manual'
    assert case['toastTypes'] == ['warning']  # 실패 토스트만 띄우고 끝내지 않음
    assert 'Ctrl+C' in case['toastMessages'][0]
    assert case['isFieldSelected'] is True
    assert case['isFieldFocused'] is True


def test_clipboard_API_가_없고_execCommand_가_예외여도_수동_복사로_안내한다(check_result):
    case = check_result['noClipboardSelectionThrows']
    assert case['method'] == 'manual'
    assert case['toastTypes'] == ['warning']
    assert case['isFieldSelected'] is True


def test_복사할_값은_콘솔에_남기지_않는다(check_result):
    assert check_result['hasSecretInConsole'] is False
