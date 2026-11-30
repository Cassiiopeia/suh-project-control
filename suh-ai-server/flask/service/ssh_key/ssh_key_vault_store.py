"""
SSH 키 보관함 저장소 (SQLite): 키 이름·용도, 비밀 키 암호문, 마지막 접속, 로그 스캔 위치
암호문은 브라우저가 관리자 키로 암호화한 값 > 서버는 풀 수 없음, 형식만 검사
"""
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass

from service.ssh_key.authorized_keys_file import apply_directory_acl

CONNECTION_TIMEOUT_SECONDS = 10
SCAN_STATE_LAST_RECORD_ID = 'last_record_id'
SCAN_STATE_LAST_SCANNED_AT = 'last_scanned_at'

SCHEMA_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS ssh_key_record (
        fingerprint TEXT PRIMARY KEY, label TEXT NOT NULL, role TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS ssh_key_vault (
        fingerprint TEXT PRIMARY KEY, format_version INTEGER NOT NULL, kdf TEXT NOT NULL,
        kdf_iterations INTEGER NOT NULL, cipher TEXT NOT NULL, salt TEXT NOT NULL, iv TEXT NOT NULL,
        ciphertext TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS ssh_key_last_login (
        fingerprint TEXT PRIMARY KEY, last_login_at TEXT NOT NULL, login_user TEXT NOT NULL)""",
    "CREATE TABLE IF NOT EXISTS ssh_key_scan_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
)


@dataclass(frozen=True)
class VaultEntry:
    """보관 암호문 1건: 형식 버전, KDF·반복 수, 암호, salt·iv·암호문(base64)"""
    format_version: int
    kdf: str
    kdf_iterations: int
    cipher: str
    salt: str
    iv: str
    ciphertext: str

    def to_dict(self) -> dict:
        return {'format_version': self.format_version, 'kdf': self.kdf, 'kdf_iterations': self.kdf_iterations,
                'cipher': self.cipher, 'salt': self.salt, 'iv': self.iv, 'ciphertext': self.ciphertext}


class SshKeyVaultStore:
    def __init__(self, path: str, directory_acl_applier=apply_directory_acl):
        self._path = path
        self._directory_acl_applier = directory_acl_applier
        self._lock = threading.Lock()
        self._is_initialized = False

    @contextmanager
    def _connection(self):
        """호출마다 짧은 연결 (요청 수가 적음), 성공 시 커밋"""
        self._ensure_initialized()
        connection = sqlite3.connect(self._path, timeout=CONNECTION_TIMEOUT_SECONDS)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _ensure_initialized(self) -> None:
        """첫 사용 시: 전용 폴더 생성 + ACL (새로 만들 때만) > 테이블 생성"""
        if self._is_initialized:
            return
        with self._lock:
            if self._is_initialized:
                return
            directory = os.path.dirname(self._path)
            if not os.path.isdir(directory):
                os.makedirs(directory, exist_ok=True)
                self._directory_acl_applier(directory)
            connection = sqlite3.connect(self._path, timeout=CONNECTION_TIMEOUT_SECONDS)
            try:
                for statement in SCHEMA_STATEMENTS:
                    connection.execute(statement)
                connection.commit()
            finally:
                connection.close()
            self._is_initialized = True

    # 키 이름·용도
    def list_records(self) -> dict[str, dict]:
        with self._connection() as connection:
            rows = connection.execute('SELECT fingerprint, label, role, created_at FROM ssh_key_record').fetchall()
        return {row['fingerprint']: dict(row) for row in rows}

    def upsert_record(self, fingerprint: str, label: str, role: str, now_text: str) -> None:
        with self._connection() as connection:
            connection.execute(
                'INSERT INTO ssh_key_record (fingerprint, label, role, created_at, updated_at) VALUES (?,?,?,?,?) '
                'ON CONFLICT(fingerprint) DO UPDATE SET label = excluded.label, role = excluded.role, '
                'updated_at = excluded.updated_at', (fingerprint, label, role, now_text, now_text))

    def delete_key(self, fingerprint: str) -> None:
        """키 삭제 시 이름·암호문·접속 기록 함께 삭제"""
        with self._connection() as connection:
            for table in ('ssh_key_record', 'ssh_key_vault', 'ssh_key_last_login'):
                connection.execute(f'DELETE FROM {table} WHERE fingerprint = ?', (fingerprint,))

    # 보관 암호문
    def has_vault_fingerprints(self) -> set[str]:
        with self._connection() as connection:
            return {row['fingerprint'] for row in connection.execute('SELECT fingerprint FROM ssh_key_vault')}

    def get_vault(self, fingerprint: str) -> VaultEntry | None:
        with self._connection() as connection:
            row = connection.execute(
                'SELECT format_version, kdf, kdf_iterations, cipher, salt, iv, ciphertext FROM ssh_key_vault '
                'WHERE fingerprint = ?', (fingerprint,)).fetchone()
        return VaultEntry(**dict(row)) if row else None

    def save_vault(self, fingerprint: str, entry: VaultEntry, now_text: str) -> None:
        with self._connection() as connection:
            connection.execute(
                'INSERT INTO ssh_key_vault (fingerprint, format_version, kdf, kdf_iterations, cipher, salt, iv, '
                'ciphertext, updated_at) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(fingerprint) DO UPDATE SET '
                'format_version = excluded.format_version, kdf = excluded.kdf, '
                'kdf_iterations = excluded.kdf_iterations, cipher = excluded.cipher, salt = excluded.salt, '
                'iv = excluded.iv, ciphertext = excluded.ciphertext, updated_at = excluded.updated_at',
                (fingerprint, entry.format_version, entry.kdf, entry.kdf_iterations, entry.cipher, entry.salt,
                 entry.iv, entry.ciphertext, now_text))

    # 마지막 접속 (sshd 로그 스캔 결과)
    def list_last_logins(self) -> dict[str, dict]:
        with self._connection() as connection:
            rows = connection.execute('SELECT fingerprint, last_login_at, login_user FROM ssh_key_last_login')
            return {row['fingerprint']: dict(row) for row in rows}

    def record_logins(self, logins: list[tuple[str, str, str]], last_record_id: int, now_text: str) -> None:
        """(지문, 시각, 계정) 목록 반영 (더 최근 시각만) + 스캔 위치 저장"""
        with self._connection() as connection:
            for fingerprint, login_at, login_user in logins:
                connection.execute(
                    'INSERT INTO ssh_key_last_login (fingerprint, last_login_at, login_user) VALUES (?,?,?) '
                    'ON CONFLICT(fingerprint) DO UPDATE SET last_login_at = excluded.last_login_at, '
                    'login_user = excluded.login_user WHERE excluded.last_login_at > ssh_key_last_login.last_login_at',
                    (fingerprint, login_at, login_user))
            self._set_scan_state(connection, SCAN_STATE_LAST_RECORD_ID, str(last_record_id))
            self._set_scan_state(connection, SCAN_STATE_LAST_SCANNED_AT, now_text)

    def get_scan_state(self) -> dict[str, str]:
        with self._connection() as connection:
            return {row['key']: row['value'] for row in connection.execute('SELECT key, value FROM ssh_key_scan_state')}

    def mark_scanned(self, now_text: str) -> None:
        with self._connection() as connection:
            self._set_scan_state(connection, SCAN_STATE_LAST_SCANNED_AT, now_text)

    @staticmethod
    def _set_scan_state(connection, key: str, value: str) -> None:
        connection.execute('INSERT INTO ssh_key_scan_state (key, value) VALUES (?,?) '
                           'ON CONFLICT(key) DO UPDATE SET value = excluded.value', (key, value))
