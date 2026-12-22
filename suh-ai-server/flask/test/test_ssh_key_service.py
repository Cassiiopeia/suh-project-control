"""SSH 키 서비스: 목록·등록·변경·삭제(마지막 키 거부)·보관 암호문, 파일 백업·보존·복원, 접속 기록 스캔"""
import os

import pytest

from service.ssh_key.ssh_key_errors import (
    CODE_FILE_WRITE_FAILED, CODE_INVALID_VAULT, CODE_KEY_NOT_FOUND, CODE_LAST_KEY,
    SshKeyError)
from ssh_key_fixtures import build_service, fingerprint_of, make_ed25519_line, make_vault

MAC_LINE = make_ed25519_line(1, 'Cassiiopeia@github')


def _raises_code(function, *args, **kwargs):
    with pytest.raises(SshKeyError) as raised:
        function(*args, **kwargs)
    return raised.value.code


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
