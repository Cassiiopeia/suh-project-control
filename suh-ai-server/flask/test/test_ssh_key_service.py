"""SSH 키 서비스: 목록·등록·변경·삭제(마지막 키 거부)·보관 암호문, 파일 백업·보존·복원, 접속 기록 스캔"""
import os

import pytest

from service.ssh_key.authorized_keys_file import parse_authorized_keys_text
from service.ssh_key.ssh_key_errors import (
    CODE_DUPLICATE_KEY, CODE_FILE_WRITE_FAILED, CODE_INVALID_VAULT, CODE_KEY_NOT_FOUND, CODE_LAST_KEY,
    CODE_VAULT_NOT_FOUND, SshKeyError)
from service.ssh_key.sshd_login_scanner import build_scan_script, parse_scan_output
from ssh_key_fixtures import FakePowershell, build_service, fingerprint_of, make_ed25519_line, make_vault

MAC_LINE = make_ed25519_line(1, 'Cassiiopeia@github')


def _raises_code(function, *args, **kwargs):
    with pytest.raises(SshKeyError) as raised:
        function(*args, **kwargs)
    return raised.value.code


def test_list_existing_key_without_record(tmp_path):
    service, _, _ = build_service(tmp_path, [MAC_LINE])
    listing = service.list_keys()
    assert len(listing['keys']) == 1
    key = listing['keys'][0]
    assert key['fingerprint'] == fingerprint_of(1)
    assert key['label'] == 'Cassiiopeia@github' and key['added_at'] is None
    assert key['has_vault'] is False and key['role'] == 'computer'
    assert key['public_key'] == MAC_LINE


def test_add_key_writes_line_record_vault_and_backup(tmp_path):
    service, keys_path, store = build_service(tmp_path, [MAC_LINE])
    created = service.add_key(make_ed25519_line(2, 'ignored'), '회사 노트북', 'ci_deploy', vault=make_vault(),
                              client_fingerprint=fingerprint_of(2))
    assert created['has_vault'] is True
    text = keys_path.read_text(encoding='utf-8')
    assert MAC_LINE in text and text.rstrip().endswith('회사 노트북')
    assert store.get_vault(fingerprint_of(2)) is not None
    assert len(os.listdir(tmp_path / 'backup')) == 1
    listed = {key['fingerprint']: key for key in service.list_keys()['keys']}
    assert listed[fingerprint_of(2)]['is_protected_role'] is True
    assert listed[fingerprint_of(2)]['added_at'] == '2026-11-30T06:00:00Z'


def test_add_key_rejects_duplicate_and_fingerprint_mismatch(tmp_path):
    service, _, _ = build_service(tmp_path, [MAC_LINE])
    assert _raises_code(service.add_key, MAC_LINE, '중복', None) == CODE_DUPLICATE_KEY
    assert _raises_code(service.add_key, make_ed25519_line(3), '노트북', None, vault=make_vault(),
                        client_fingerprint=fingerprint_of(4)) == CODE_INVALID_VAULT


@pytest.mark.parametrize('vault_change', [
    {'kdf_iterations': 1000}, {'kdf': 'MD5'}, {'cipher': 'AES-128-CBC'}, {'format_version': 2},
    {'iv': 'AAAA'}, {'salt': 'AAAA'}, {'ciphertext': 'not base64!'},
])
def test_add_key_rejects_bad_vault(tmp_path, vault_change):
    service, _, _ = build_service(tmp_path, [MAC_LINE])
    vault = {**make_vault(), **vault_change}
    assert _raises_code(service.add_key, make_ed25519_line(5), '노트북', None, vault=vault,
                        client_fingerprint=fingerprint_of(5)) == CODE_INVALID_VAULT


def test_add_key_rejects_plaintext_private_key_in_vault(tmp_path):
    service, _, _ = build_service(tmp_path, [MAC_LINE])
    vault = make_vault(b'-----BEGIN OPENSSH PRIVATE KEY-----\nabc')
    assert _raises_code(service.add_key, make_ed25519_line(5), '노트북', None, vault=vault,
                        client_fingerprint=fingerprint_of(5)) == CODE_INVALID_VAULT


def test_add_key_rolls_back_record_when_file_write_fails(tmp_path):
    service, keys_path, store = build_service(tmp_path, [MAC_LINE])

    def failing_acl(path, owner):
        raise OSError('acl failed')

    service._keys_file._acl_applier = failing_acl
    assert _raises_code(service.add_key, make_ed25519_line(6), '노트북', None, vault=make_vault(),
                        client_fingerprint=fingerprint_of(6)) == CODE_FILE_WRITE_FAILED
    assert keys_path.read_text(encoding='utf-8').strip() == MAC_LINE
    assert store.get_vault(fingerprint_of(6)) is None and fingerprint_of(6) not in store.list_records()
    assert not [name for name in os.listdir(keys_path.parent) if name.startswith('.authorized_keys.tmp')]


def test_delete_refuses_last_key_and_unknown(tmp_path):
    service, keys_path, _ = build_service(tmp_path, [MAC_LINE])
    assert _raises_code(service.delete_key, fingerprint_of(1)) == CODE_LAST_KEY
    assert _raises_code(service.delete_key, fingerprint_of(9)) == CODE_KEY_NOT_FOUND
    assert keys_path.read_text(encoding='utf-8').strip() == MAC_LINE


def test_delete_removes_line_and_vault_and_keeps_unknown_lines(tmp_path):
    comment_line = '# 손으로 남긴 메모'
    option_line = 'from="10.0.0.1" ' + make_ed25519_line(7, 'restricted')
    service, keys_path, store = build_service(tmp_path, [comment_line, MAC_LINE, option_line])
    service.add_key(make_ed25519_line(2), '지울 키', None, vault=make_vault(), client_fingerprint=fingerprint_of(2))
    deleted = service.delete_key(fingerprint_of(2))
    assert deleted['label'] == '지울 키'
    text = keys_path.read_text(encoding='utf-8')
    assert comment_line in text and MAC_LINE in text and option_line in text
    assert fingerprint_of(2) not in text and store.get_vault(fingerprint_of(2)) is None
    listed = {key['fingerprint']: key for key in service.list_keys()['keys']}
    assert listed[fingerprint_of(7)]['has_options'] is True


def test_vault_get_and_replace(tmp_path):
    service, _, _ = build_service(tmp_path, [MAC_LINE])
    assert _raises_code(service.get_vault, fingerprint_of(1)) == CODE_VAULT_NOT_FOUND
    assert _raises_code(service.replace_vault, fingerprint_of(1), make_vault()) == CODE_VAULT_NOT_FOUND
    service.add_key(make_ed25519_line(2), '보관 키', None, vault=make_vault(), client_fingerprint=fingerprint_of(2))
    replacement = make_vault(b'\x11' * 40)
    service.replace_vault(fingerprint_of(2), replacement)
    assert service.get_vault(fingerprint_of(2))['vault']['ciphertext'] == replacement['ciphertext']


def test_update_key_label_and_role(tmp_path):
    service, _, _ = build_service(tmp_path, [MAC_LINE])
    service.update_key(fingerprint_of(1), '맥 GBrain 터널', 'tunnel')
    key = service.list_keys()['keys'][0]
    assert key['label'] == '맥 GBrain 터널' and key['is_protected_role'] is True


def test_utf16_file_is_read(tmp_path):
    service, keys_path, _ = build_service(tmp_path)
    keys_path.write_bytes(b'\xff\xfe' + (MAC_LINE + '\r\n').encode('utf-16-le'))
    assert service.list_keys()['keys'][0]['fingerprint'] == fingerprint_of(1)


def test_parse_authorized_keys_text_skips_blank_and_comments():
    lines = parse_authorized_keys_text('\n# memo\n' + MAC_LINE + '\ngarbage line\n')
    assert [line.fingerprint is not None for line in lines] == [False, False, True, False]


def test_scan_output_parsing_and_last_login(tmp_path):
    output = (f'A\t101\t2026-11-30T05:30:00Z\tAccepted publickey for kimchi from 172.30.1.99 port 5 ssh2: '
              f'ED25519 {fingerprint_of(1)}\r\nA\t102\t2026-11-30T05:31:00Z\tFailed password for root\r\nM\t150')
    logins, last_record_id = parse_scan_output(output, 100)
    assert logins == [(fingerprint_of(1), '2026-11-30T05:30:00Z', 'kimchi')] and last_record_id == 150
    powershell = FakePowershell(output)
    service, _, store = build_service(tmp_path, [MAC_LINE], is_scan_supported=True, powershell=powershell)
    service._scanner.scan_now()
    key = service.list_keys()['keys'][0]
    assert key['last_login_at'] == '2026-11-30T05:30:00Z' and key['is_recently_used'] is True
    assert store.get_scan_state()['last_record_id'] == '150'
    # 다음 스캔은 지난 위치 다음부터
    service._scanner.scan_now()
    assert '$last=150;' in powershell.scripts[-1]


def test_build_scan_script_always_caps_event_count():
    """밀린 로그가 많아도 한 번에 최신 N건만 읽어야 제한 시간 안에 끝남 (첫 스캔·이어 읽기 공통)"""
    assert '-MaxEvents 50000' in build_scan_script(0)
    incremental = build_scan_script(5)
    assert 'EventRecordID>$last' in incremental and incremental.count('-MaxEvents 50000') == 2
