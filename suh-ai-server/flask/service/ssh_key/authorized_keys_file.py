"""
authorized_keys 파일 읽기·쓰기: 줄 해석(지문), 백업 > 임시 파일 > ACL > 바꿔치기 > 확인 > 실패 시 복원
알 수 없는 줄(주석·옵션 붙은 줄 포함)은 지우지 않고 그대로 보존
"""
import logging
import os
import shutil
import subprocess
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime

from config.ssh_key_config import BACKUP_KEEP_COUNT
from service.ssh_key.public_key_parser import ALLOWED_KEY_TYPES, SshKeyError, compute_fingerprint, decode_key_blob
from service.ssh_key.ssh_key_errors import CODE_FILE_READ_FAILED, CODE_FILE_WRITE_FAILED

logger = logging.getLogger(__name__)

# 파일 ACL: SYSTEM(S-1-5-18), Administrators(S-1-5-32-544) 는 SID 로 지정 (한국어 Windows 이름 차이 회피)
SYSTEM_SID = '*S-1-5-18'
ADMINISTRATORS_SID = '*S-1-5-32-544'
ICACLS_TIMEOUT_SECONDS = 15
BACKUP_FILE_PREFIX = 'authorized_keys_'
# 백업 이름: authorized_keys_{yyyyMMddHHmmss}_{마이크로초}
BACKUP_TIMESTAMP_FORMAT = '%Y%m%d%H%M%S_%f'


@dataclass(frozen=True)
class AuthorizedKeyLine:
    """파일 한 줄: 원문, 지문(키 줄이 아니면 None), 종류, blob(base64), 주석, 옵션 접두어 여부"""
    raw_line: str
    fingerprint: str | None
    key_type: str | None
    blob_base64: str | None
    comment: str
    has_options: bool


def parse_authorized_keys_text(text: str) -> list[AuthorizedKeyLine]:
    """파일 내용 > 줄 목록 (키 종류 단어를 찾아 그 다음 값을 blob 으로 해석)"""
    return [_parse_line(raw_line) for raw_line in text.splitlines()]


def _parse_line(raw_line: str) -> AuthorizedKeyLine:
    stripped = raw_line.strip()
    if not stripped or stripped.startswith('#'):
        return AuthorizedKeyLine(raw_line, None, None, None, '', False)
    fields = stripped.split()
    for index, field in enumerate(fields[:-1]):
        if field in ALLOWED_KEY_TYPES or field.startswith(('ssh-', 'ecdsa-', 'sk-')):
            try:
                blob = decode_key_blob(fields[index + 1])
            except SshKeyError:
                break
            return AuthorizedKeyLine(raw_line, compute_fingerprint(blob), field, fields[index + 1],
                                     ' '.join(fields[index + 2:]), index > 0)
    return AuthorizedKeyLine(raw_line, None, None, None, '', False)


def apply_windows_acl(path: str, owner_account: str) -> None:
    """상속 끊고 SYSTEM·Administrators·소유 계정만 모든 권한 (sshd StrictModes 조건)"""
    if os.name != 'nt':
        return
    command = ['icacls', path, '/inheritance:r',
               '/grant:r', f'{SYSTEM_SID}:F', '/grant:r', f'{ADMINISTRATORS_SID}:F',
               '/grant:r', f'{owner_account}:F']
    completed = subprocess.run(command, capture_output=True, timeout=ICACLS_TIMEOUT_SECONDS)
    if completed.returncode != 0:
        raise OSError(f'icacls exit {completed.returncode}')


def apply_directory_acl(path: str) -> None:
    """백업·보관함 폴더: 상속 끊고 SYSTEM·Administrators 만 (하위 파일에 상속)"""
    if os.name != 'nt':
        return
    command = ['icacls', path, '/inheritance:r',
               '/grant:r', f'{SYSTEM_SID}:(OI)(CI)F', '/grant:r', f'{ADMINISTRATORS_SID}:(OI)(CI)F']
    completed = subprocess.run(command, capture_output=True, timeout=ICACLS_TIMEOUT_SECONDS)
    if completed.returncode != 0:
        raise OSError(f'icacls exit {completed.returncode}')


class AuthorizedKeysFile:
    """authorized_keys 한 개 관리 (쓰기는 프로세스 안에서 한 번에 하나)"""

    def __init__(self, path: str, owner_account: str, backup_directory: str,
                 acl_applier=apply_windows_acl, directory_acl_applier=apply_directory_acl):
        self.path = path
        self._owner_account = owner_account
        self._backup_directory = backup_directory
        self._acl_applier = acl_applier
        self._directory_acl_applier = directory_acl_applier
        self._write_lock = threading.Lock()

    def read_lines(self) -> list[AuthorizedKeyLine]:
        return parse_authorized_keys_text(self._read_text())

    def modification_time(self) -> datetime | None:
        try:
            return datetime.fromtimestamp(os.path.getmtime(self.path))
        except OSError:
            return None

    def append_line(self, new_line: str, fingerprint: str) -> None:
        """한 줄 추가 (이미 같은 지문이 있으면 호출부가 먼저 막음)"""
        with self._write_lock:
            lines = [line.raw_line for line in self.read_lines()]
            lines.append(new_line)
            expected = self._fingerprints_of(lines)
            self._replace_contents(lines, expected)
        logger.info('[ssh key] added : %s', fingerprint)

    def remove_fingerprint(self, fingerprint: str) -> int:
        """지문이 같은 줄 모두 삭제 > 지운 줄 수"""
        with self._write_lock:
            current = self.read_lines()
            kept = [line.raw_line for line in current if line.fingerprint != fingerprint]
            removed_count = len(current) - len(kept)
            if removed_count:
                self._replace_contents(kept, self._fingerprints_of(kept))
        logger.info('[ssh key] removed : %s (%d lines)', fingerprint, removed_count)
        return removed_count

    def _read_text(self) -> str:
        try:
            with open(self.path, 'rb') as file:
                data = file.read()
        except FileNotFoundError:
            return ''
        except OSError as error:
            raise SshKeyError('키 파일을 읽지 못했어요.', CODE_FILE_READ_FAILED, 500) from error
        # PowerShell 기본 저장(UTF-16 LE BOM)도 읽음
        if data.startswith(b'\xff\xfe'):
            return data.decode('utf-16')
        return data.decode('utf-8-sig', errors='replace')

    @staticmethod
    def _fingerprints_of(raw_lines: list[str]) -> set[str]:
        return {line.fingerprint for line in parse_authorized_keys_text('\n'.join(raw_lines)) if line.fingerprint}

    def _replace_contents(self, raw_lines: list[str], expected_fingerprints: set[str]) -> None:
        """백업 > 임시 파일 쓰기 > ACL > 바꿔치기 > 다시 읽어 확인 > 실패 시 백업 복원"""
        backup_path = self._create_backup()
        directory = os.path.dirname(self.path) or '.'
        temporary_path = os.path.join(directory, f'.authorized_keys.tmp-{uuid.uuid4().hex}')
        try:
            with open(temporary_path, 'w', encoding='utf-8', newline='\n') as file:
                file.write('\n'.join(raw_lines) + ('\n' if raw_lines else ''))
                file.flush()
                os.fsync(file.fileno())
            self._acl_applier(temporary_path, self._owner_account)
            os.replace(temporary_path, self.path)
            if self._fingerprints_of([line.raw_line for line in self.read_lines()]) != expected_fingerprints:
                raise OSError('verification mismatch after write')
        except (OSError, subprocess.SubprocessError) as error:
            logger.error('[ssh key] write failed : %s', type(error).__name__)
            self._restore_backup(backup_path)
            raise SshKeyError('키 파일을 저장하지 못해서 원래대로 되돌렸어요.', CODE_FILE_WRITE_FAILED, 500) from error
        finally:
            # 임시 파일 정리 (성공·실패 공통)
            if os.path.exists(temporary_path):
                os.remove(temporary_path)

    def _create_backup(self) -> str | None:
        """백업: {백업 폴더}/authorized_keys_{시각} (원본 없으면 None), 오래된 것 정리"""
        if not os.path.exists(self.path):
            return None
        try:
            is_new_directory = not os.path.isdir(self._backup_directory)
            os.makedirs(self._backup_directory, exist_ok=True)
            if is_new_directory:
                self._directory_acl_applier(self._backup_directory)
            backup_path = os.path.join(self._backup_directory,
                                       BACKUP_FILE_PREFIX + datetime.now().strftime(BACKUP_TIMESTAMP_FORMAT))
            shutil.copyfile(self.path, backup_path)
        except (OSError, subprocess.SubprocessError) as error:
            raise SshKeyError('키 파일 백업을 만들지 못해서 바꾸지 않았어요.', CODE_FILE_WRITE_FAILED, 500) from error
        self._prune_backups()
        return backup_path

    def _prune_backups(self) -> None:
        backups = sorted(name for name in os.listdir(self._backup_directory) if name.startswith(BACKUP_FILE_PREFIX))
        for name in backups[:-BACKUP_KEEP_COUNT]:
            os.remove(os.path.join(self._backup_directory, name))

    def _restore_backup(self, backup_path: str | None) -> None:
        if not backup_path:
            return
        try:
            shutil.copyfile(backup_path, self.path)
            self._acl_applier(self.path, self._owner_account)
        except (OSError, subprocess.SubprocessError):
            logger.critical('[ssh key] restore failed : backup kept at %s', backup_path)
