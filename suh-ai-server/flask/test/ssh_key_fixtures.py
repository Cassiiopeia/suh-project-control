"""SSH 키 테스트 공통: 공개 키 줄 만들기, 서비스 조립 (임시 폴더, ACL·PowerShell 없음)"""
import base64
import os
import struct
from datetime import datetime, timezone

from service.ssh_key.authorized_keys_file import AuthorizedKeysFile
from service.ssh_key.public_key_parser import compute_fingerprint
from service.ssh_key.ssh_key_service import SshKeyService
from service.ssh_key.ssh_key_vault_store import SshKeyVaultStore
from service.ssh_key.sshd_login_scanner import SshdLoginScanner

FIXED_NOW = datetime(2026, 11, 30, 6, 0, 0, tzinfo=timezone.utc)


def ssh_string(data: bytes) -> bytes:
    return struct.pack('>I', len(data)) + data


def make_ed25519_blob(seed_byte: int) -> bytes:
    return ssh_string(b'ssh-ed25519') + ssh_string(bytes([seed_byte]) * 32)


def make_ed25519_line(seed_byte: int, comment: str = 'test@host') -> str:
    return f'ssh-ed25519 {base64.b64encode(make_ed25519_blob(seed_byte)).decode()} {comment}'.rstrip()


def make_rsa_line(bits: int) -> str:
    modulus = (1 << (bits - 1)) | 1
    blob = ssh_string(b'ssh-rsa') + ssh_string(b'\x01\x00\x01') + ssh_string(
        b'\x00' + modulus.to_bytes((bits + 7) // 8, 'big'))
    return f'ssh-rsa {base64.b64encode(blob).decode()} rsa@host'


def fingerprint_of(seed_byte: int) -> str:
    return compute_fingerprint(make_ed25519_blob(seed_byte))


def make_vault(ciphertext_bytes: bytes = b'\x8a' * 64) -> dict:
    return {'format_version': 1, 'kdf': 'PBKDF2-SHA256', 'kdf_iterations': 600000, 'cipher': 'AES-256-GCM',
            'salt': base64.b64encode(os.urandom(16)).decode(), 'iv': base64.b64encode(os.urandom(12)).decode(),
            'ciphertext': base64.b64encode(ciphertext_bytes).decode()}


class FakePowershell:
    def __init__(self, output_text: str = 'M\t0'):
        self.output_text = output_text
        self.scripts = []

    def __call__(self, script: str) -> str:
        self.scripts.append(script)
        return self.output_text


def build_service(tmp_path, initial_lines=(), is_scan_supported=False, powershell=None):
    keys_path = tmp_path / 'ssh' / 'authorized_keys'
    keys_path.parent.mkdir(parents=True, exist_ok=True)
    if initial_lines:
        keys_path.write_text('\n'.join(initial_lines) + '\n', encoding='utf-8')
    store = SshKeyVaultStore(str(tmp_path / 'vault' / 'ssh_key_vault.db'), directory_acl_applier=lambda path: None)
    keys_file = AuthorizedKeysFile(str(keys_path), 'kimchi', str(tmp_path / 'backup'),
                                   acl_applier=lambda path, owner: None, directory_acl_applier=lambda path: None)
    scanner = SshdLoginScanner(store, powershell_runner=powershell or FakePowershell(),
                               is_supported=is_scan_supported, clock=lambda: FIXED_NOW)
    return SshKeyService(keys_file, store, scanner, clock=lambda: FIXED_NOW), keys_path, store
