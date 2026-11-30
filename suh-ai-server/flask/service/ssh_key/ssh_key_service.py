"""
SSH 키 관리 서비스: 목록(이름·용도·마지막 접속·보관 여부), 등록, 이름·용도 변경, 삭제, 보관 암호문 조회·교체
등록 순서: 검사 > DB(이름·암호문) > 파일 추가 (파일 실패 시 DB 되돌림) / 삭제: 마지막 키 거부 > 파일 > DB
"""
import base64
import binascii
import re
from datetime import datetime, timedelta, timezone

from config import ssh_key_config as config
from service.ssh_key.authorized_keys_file import AuthorizedKeysFile
from service.ssh_key.public_key_parser import normalize_label, parse_public_key_line
from service.ssh_key.ssh_key_errors import (
    CODE_DUPLICATE_KEY, CODE_INVALID_REQUEST, CODE_INVALID_ROLE, CODE_INVALID_VAULT, CODE_KEY_NOT_FOUND,
    CODE_LAST_KEY, CODE_VAULT_NOT_FOUND, SshKeyError)
from service.ssh_key.ssh_key_vault_store import SshKeyVaultStore, VaultEntry
from service.ssh_key.sshd_login_scanner import UTC_TEXT_FORMAT, SshdLoginScanner

FINGERPRINT_PATTERN = re.compile(r'^SHA256:[A-Za-z0-9+/]{43}$')
VAULT_SALT_MIN_BYTES = 16
VAULT_SALT_MAX_BYTES = 64
VAULT_IV_BYTES = 12  # AES-GCM 권장 nonce 길이
VAULT_MIN_CIPHERTEXT_BYTES = 17  # 평문 1바이트 이상 + GCM 태그 16바이트
VAULT_MAX_KDF_ITERATIONS = 10000000
# 평문 비밀 키가 암호문 칸에 잘못 실려 오는 경우 거부 (브라우저 버그 방어)
PLAINTEXT_PRIVATE_KEY_MARKER = b'PRIVATE KEY'


def validate_fingerprint(raw_fingerprint) -> str:
    if not isinstance(raw_fingerprint, str) or not FINGERPRINT_PATTERN.match(raw_fingerprint):
        raise SshKeyError('키 지문 형식이 맞지 않아요.', CODE_INVALID_REQUEST)
    return raw_fingerprint


def validate_role(raw_role) -> str:
    role = raw_role or config.KEY_ROLE_COMPUTER
    if role not in config.KEY_ROLES:
        raise SshKeyError('키 용도를 다시 골라 주세요.', CODE_INVALID_ROLE)
    return role


def validate_vault(raw_vault) -> VaultEntry:
    """브라우저가 보낸 암호문 형식 검사 (내용은 풀지 않음)"""
    if not isinstance(raw_vault, dict):
        raise SshKeyError('보관할 암호문 형식이 맞지 않아요.', CODE_INVALID_VAULT)
    try:
        entry = VaultEntry(format_version=int(raw_vault['format_version']), kdf=str(raw_vault['kdf']),
                           kdf_iterations=int(raw_vault['kdf_iterations']), cipher=str(raw_vault['cipher']),
                           salt=str(raw_vault['salt']), iv=str(raw_vault['iv']),
                           ciphertext=str(raw_vault['ciphertext']))
    except (KeyError, TypeError, ValueError):
        raise SshKeyError('보관할 암호문 형식이 맞지 않아요.', CODE_INVALID_VAULT) from None
    is_known_scheme = (entry.format_version == config.VAULT_FORMAT_VERSION and entry.kdf == config.VAULT_KDF_NAME
                       and entry.cipher == config.VAULT_CIPHER_NAME
                       and config.VAULT_MIN_KDF_ITERATIONS <= entry.kdf_iterations <= VAULT_MAX_KDF_ITERATIONS)
    if not is_known_scheme or len(entry.ciphertext) > config.MAX_VAULT_CIPHERTEXT_LENGTH:
        raise SshKeyError('보관할 암호문 형식이 맞지 않아요.', CODE_INVALID_VAULT)
    salt, iv, ciphertext = (_decode_base64(entry.salt), _decode_base64(entry.iv), _decode_base64(entry.ciphertext))
    is_valid_size = (VAULT_SALT_MIN_BYTES <= len(salt) <= VAULT_SALT_MAX_BYTES and len(iv) == VAULT_IV_BYTES
                     and len(ciphertext) >= VAULT_MIN_CIPHERTEXT_BYTES)
    if not is_valid_size or PLAINTEXT_PRIVATE_KEY_MARKER in ciphertext:
        raise SshKeyError('보관할 암호문 형식이 맞지 않아요.', CODE_INVALID_VAULT)
    return entry


def _decode_base64(text: str) -> bytes:
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise SshKeyError('보관할 암호문 형식이 맞지 않아요.', CODE_INVALID_VAULT) from None


class SshKeyService:
    def __init__(self, keys_file: AuthorizedKeysFile, store: SshKeyVaultStore, scanner: SshdLoginScanner,
                 clock=None):
        self._keys_file = keys_file
        self._store = store
        self._scanner = scanner
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def list_keys(self) -> dict:
        """등록 키 목록 (지문 기준 중복 제거) + 읽지 못한 줄 수, 접속 기록 스캔은 필요할 때 뒤에서 시작"""
        self._scanner.request_scan_if_stale()
        lines = self._keys_file.read_lines()
        records = self._store.list_records()
        vault_fingerprints = self._store.has_vault_fingerprints()
        last_logins = self._store.list_last_logins()
        keys, seen_fingerprints = [], set()
        for line in lines:
            if not line.fingerprint or line.fingerprint in seen_fingerprints:
                continue
            seen_fingerprints.add(line.fingerprint)
            keys.append(self._describe_key(line, records.get(line.fingerprint), last_logins.get(line.fingerprint),
                                           line.fingerprint in vault_fingerprints))
        unreadable_line_count = sum(1 for line in lines if not line.fingerprint and line.raw_line.strip()
                                    and not line.raw_line.strip().startswith('#'))
        return {'keys': keys, 'unreadable_line_count': unreadable_line_count,
                'authorized_keys_path': self._keys_file.path,
                'last_login_scanned_at': self._store.get_scan_state().get('last_scanned_at')}

    def add_key(self, public_key_text, label, role, vault=None, client_fingerprint=None) -> dict:
        """공개 키 등록 (+ 선택: 비밀 키 암호문 보관)"""
        parsed = parse_public_key_line(public_key_text)
        normalized_label = normalize_label(label)
        validated_role = validate_role(role)
        vault_entry = validate_vault(vault) if vault is not None else None
        if vault_entry and client_fingerprint != parsed.fingerprint:
            # 보관 암호문은 브라우저가 계산한 지문을 AAD 로 묶음 > 서버 계산값과 같아야 함
            raise SshKeyError('키 지문이 맞지 않아 보관하지 않았어요.', CODE_INVALID_VAULT)
        if any(line.fingerprint == parsed.fingerprint for line in self._keys_file.read_lines()):
            raise SshKeyError('이미 등록된 키예요.', CODE_DUPLICATE_KEY, 409)
        now_text = self._now_text()
        self._store.upsert_record(parsed.fingerprint, normalized_label, validated_role, now_text)
        if vault_entry:
            self._store.save_vault(parsed.fingerprint, vault_entry, now_text)
        try:
            self._keys_file.append_line(parsed.to_authorized_keys_line(normalized_label), parsed.fingerprint)
        except SshKeyError:
            self._store.delete_key(parsed.fingerprint)
            raise
        return {'fingerprint': parsed.fingerprint, 'key_type': parsed.key_type, 'label': normalized_label,
                'role': validated_role, 'has_vault': vault_entry is not None}

    def update_key(self, fingerprint, label, role) -> dict:
        """이름·용도 변경 (DB 만, authorized_keys 주석은 그대로)"""
        fingerprint = validate_fingerprint(fingerprint)
        self._require_registered(fingerprint)
        normalized_label, validated_role = normalize_label(label), validate_role(role)
        self._store.upsert_record(fingerprint, normalized_label, validated_role, self._now_text())
        return {'fingerprint': fingerprint, 'label': normalized_label, 'role': validated_role}

    def delete_key(self, fingerprint) -> dict:
        """키 삭제: 마지막 키 거부 > 파일에서 삭제 > 이름·암호문·접속 기록 삭제"""
        fingerprint = validate_fingerprint(fingerprint)
        registered_fingerprints = {line.fingerprint for line in self._keys_file.read_lines() if line.fingerprint}
        if fingerprint not in registered_fingerprints:
            raise SshKeyError('등록되지 않은 키예요. 목록을 새로 고쳐 주세요.', CODE_KEY_NOT_FOUND, 404)
        if len(registered_fingerprints) <= 1:
            raise SshKeyError('마지막 남은 키는 지울 수 없어요. 새 키를 먼저 등록해 주세요.', CODE_LAST_KEY, 409)
        record = self._store.list_records().get(fingerprint) or {}
        self._keys_file.remove_fingerprint(fingerprint)
        self._store.delete_key(fingerprint)
        return {'fingerprint': fingerprint, 'label': record.get('label'), 'role': record.get('role')}

    def get_vault(self, fingerprint) -> dict:
        fingerprint = validate_fingerprint(fingerprint)
        self._require_registered(fingerprint)
        entry = self._store.get_vault(fingerprint)
        if entry is None:
            raise SshKeyError('이 키는 보관한 비밀 키가 없어요.', CODE_VAULT_NOT_FOUND, 404)
        return {'fingerprint': fingerprint, 'vault': entry.to_dict()}

    def replace_vault(self, fingerprint, vault) -> dict:
        """다시 잠그기: 브라우저가 새 관리자 키로 다시 암호화한 값으로 교체 (보관한 키만)"""
        fingerprint = validate_fingerprint(fingerprint)
        self._require_registered(fingerprint)
        entry = validate_vault(vault)
        if self._store.get_vault(fingerprint) is None:
            raise SshKeyError('이 키는 보관한 비밀 키가 없어요.', CODE_VAULT_NOT_FOUND, 404)
        self._store.save_vault(fingerprint, entry, self._now_text())
        return {'fingerprint': fingerprint, 'has_vault': True}

    def _require_registered(self, fingerprint: str) -> None:
        if not any(line.fingerprint == fingerprint for line in self._keys_file.read_lines()):
            raise SshKeyError('등록되지 않은 키예요. 목록을 새로 고쳐 주세요.', CODE_KEY_NOT_FOUND, 404)

    def _describe_key(self, line, record, last_login, has_vault) -> dict:
        role = (record or {}).get('role') or config.KEY_ROLE_COMPUTER
        last_login_at = (last_login or {}).get('last_login_at')
        return {
            'fingerprint': line.fingerprint,
            'key_type': line.key_type,
            'public_key': f'{line.key_type} {line.blob_base64} {line.comment}'.rstrip(),
            'label': (record or {}).get('label') or line.comment or '이름 없음',
            'comment': line.comment,
            'role': role,
            'added_at': (record or {}).get('created_at'),
            'last_login_at': last_login_at,
            'login_user': (last_login or {}).get('login_user'),
            'has_vault': has_vault,
            'has_options': line.has_options,
            'is_protected_role': role in config.PROTECTED_KEY_ROLES,
            'is_recently_used': self._is_recent(last_login_at),
        }

    def _is_recent(self, last_login_at) -> bool:
        if not last_login_at:
            return False
        login_time = datetime.strptime(last_login_at, UTC_TEXT_FORMAT).replace(tzinfo=timezone.utc)
        return self._clock() - login_time <= timedelta(hours=config.RECENTLY_USED_WARNING_HOURS)

    def _now_text(self) -> str:
        return self._clock().strftime(UTC_TEXT_FORMAT)


def build_default_service() -> SshKeyService:
    """운영 설정으로 조립 (라우터가 모듈 단일 객체로 사용)"""
    store = SshKeyVaultStore(config.VAULT_DATABASE_PATH)
    keys_file = AuthorizedKeysFile(config.get_authorized_keys_path(), config.get_authorized_keys_owner(),
                                   config.get_backup_directory())
    return SshKeyService(keys_file, store, SshdLoginScanner(store))
