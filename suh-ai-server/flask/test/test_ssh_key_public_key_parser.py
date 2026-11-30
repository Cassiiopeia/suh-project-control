"""공개 키 한 줄 검사: 허용 종류, 비밀 키·옵션·여러 줄 거부, 지문, 이름 검사"""
import pytest

from service.ssh_key.public_key_parser import normalize_label, parse_public_key_line
from service.ssh_key.ssh_key_errors import (
    CODE_INVALID_LABEL, CODE_INVALID_PUBLIC_KEY, CODE_OPTIONS_REJECTED, CODE_PRIVATE_KEY_REJECTED,
    CODE_UNSUPPORTED_KEY_TYPE, CODE_WEAK_RSA_KEY, SshKeyError)
from ssh_key_fixtures import fingerprint_of, make_ed25519_line, make_rsa_line

# 실제 ssh-keygen 공개 키 (테스트용으로 만든 버리는 키) > 지문은 ssh-keygen -lf 결과
REAL_ED25519_LINE = ('ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJ4X/V7wqP8mE8IRqlFkubTr1zI6mGbZ2iJf82HiAy4Q '
                     'throwaway@example')
REAL_ED25519_FINGERPRINT = 'SHA256:h8kSZe/tONIOkIk3Gk0Bz2n8NB0ufvU33ofkPD1e/Z4'


def _error_code(text):
    with pytest.raises(SshKeyError) as raised:
        parse_public_key_line(text)
    return raised.value.code


def test_parses_ed25519_and_computes_fingerprint():
    parsed = parse_public_key_line(make_ed25519_line(7, 'me@laptop'))
    assert parsed.key_type == 'ssh-ed25519'
    assert parsed.fingerprint == fingerprint_of(7)
    assert parsed.comment == 'me@laptop'
    assert parsed.to_authorized_keys_line('맥북 회사').endswith(' 맥북 회사')


def test_fingerprint_matches_ssh_keygen():
    assert parse_public_key_line(REAL_ED25519_LINE).fingerprint == REAL_ED25519_FINGERPRINT


def test_accepts_surrounding_whitespace_and_missing_comment():
    assert parse_public_key_line('  ' + make_ed25519_line(1, '') + '\n').comment == ''


@pytest.mark.parametrize('text', [
    '-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----',
    '-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----',
    'PuTTY-User-Key-File-3: ssh-ed25519\nEncryption: none',
])
def test_rejects_private_keys(text):
    assert _error_code(text) == CODE_PRIVATE_KEY_REJECTED


@pytest.mark.parametrize('prefix', ['command="rm -rf /"', 'from="1.2.3.4"', 'no-pty', 'restrict',
                                    'no-port-forwarding,no-pty'])
def test_rejects_option_prefixes(prefix):
    assert _error_code(f'{prefix} {make_ed25519_line(2)}') == CODE_OPTIONS_REJECTED


def test_rejects_multiple_lines():
    assert _error_code(make_ed25519_line(1) + '\n' + make_ed25519_line(2)) == CODE_INVALID_PUBLIC_KEY


@pytest.mark.parametrize('text', ['ssh-dss AAAAB3NzaC1kc3MAAACBAP', 'hello world'])
def test_rejects_unsupported_types(text):
    assert _error_code(text) == CODE_UNSUPPORTED_KEY_TYPE


def test_rejects_type_mismatch_and_broken_base64():
    blob = make_ed25519_line(3).split()[1]
    assert _error_code(f'ecdsa-sha2-nistp256 {blob}') == CODE_INVALID_PUBLIC_KEY
    assert _error_code('ssh-ed25519 not*base64') == CODE_INVALID_PUBLIC_KEY
    assert _error_code('ssh-ed25519 ' + blob[:-8]) == CODE_INVALID_PUBLIC_KEY
    assert _error_code('ssh-ed25519') == CODE_INVALID_PUBLIC_KEY


def test_rsa_minimum_bits():
    assert parse_public_key_line(make_rsa_line(3072)).rsa_bits == 3072
    assert _error_code(make_rsa_line(1024)) == CODE_WEAK_RSA_KEY


def test_rejects_empty_and_non_string():
    assert _error_code('') == CODE_INVALID_PUBLIC_KEY
    assert _error_code(None) == CODE_INVALID_PUBLIC_KEY


def test_normalize_label():
    assert normalize_label('  회사   맥북 (2026) ') == '회사 맥북 (2026)'
    for bad in ('', '   ', 'a' * 65, 'semi;colon', 'x\x00y', None):
        with pytest.raises(SshKeyError) as raised:
            normalize_label(bad)
        assert raised.value.code == CODE_INVALID_LABEL
