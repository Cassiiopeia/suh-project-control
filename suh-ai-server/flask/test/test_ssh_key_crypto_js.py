"""ssh-key-crypto.js: 만든 비밀 키 파일을 ssh-keygen 이 읽는지, 공개 키·지문 일치, 보관 왕복·틀린 키·변조 거부
node 18+ 와 ssh-keygen 이 없으면 건너뜀"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

CHECK_SCRIPT = Path(__file__).resolve().parent / 'js' / 'ssh_key_crypto_check.js'

pytestmark = pytest.mark.skipif(not (shutil.which('node') and shutil.which('ssh-keygen')),
                                reason='node 또는 ssh-keygen 없음')


@pytest.fixture(scope='module')
def check_result(tmp_path_factory):
    output_directory = tmp_path_factory.mktemp('ssh-key-crypto')
    completed = subprocess.run(['node', str(CHECK_SCRIPT), str(output_directory)],
                               capture_output=True, text=True, timeout=120)
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


def test_private_key_file_is_readable_by_ssh_keygen(check_result):
    """ssh-keygen -y: 비밀 키 파일 > 공개 키 (브라우저가 만든 공개 키 줄과 같아야 함)"""
    derived = subprocess.run(['ssh-keygen', '-y', '-f', check_result['privateKeyPath']],
                             capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    assert derived.returncode == 0, derived.stderr
    assert derived.stdout.split()[:2] == check_result['publicKeyLine'].split()[:2]


def test_fingerprint_matches_ssh_keygen(check_result, tmp_path):
    public_key_path = tmp_path / 'check.pub'
    public_key_path.write_text(check_result['publicKeyLine'] + '\n', encoding='utf-8')
    listed = subprocess.run(['ssh-keygen', '-l', '-f', str(public_key_path)], capture_output=True, text=True,
                            timeout=30)
    assert listed.returncode == 0, listed.stderr
    assert listed.stdout.split()[1] == check_result['fingerprint']


def test_private_key_file_mode_is_owner_only(check_result):
    if os.name == 'nt':
        pytest.skip('POSIX 권한 검사')
    assert os.stat(check_result['privateKeyPath']).st_mode & 0o777 == 0o600


def test_vault_round_trip_and_rejections(check_result):
    assert check_result['vaultIterations'] >= 600000
    assert check_result['isRoundTripEqual'] is True
    assert check_result['isWrongKeyRejected'] is True
    assert check_result['isTamperRejected'] is True
    assert check_result['isOtherFingerprintRejected'] is True
    assert check_result['hasPlaintextInVault'] is False
