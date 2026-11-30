"""
sshd 키 접속 기록 스캔: OpenSSH/Operational 로그의 "Accepted publickey" > 지문별 마지막 접속
지난 위치(EventRecordID) 다음부터만 읽음, 목록 요청을 막지 않게 백그라운드 스레드 1개로 실행
"""
import logging
import os
import re
import subprocess
import threading
from datetime import datetime, timedelta, timezone

from config.ssh_key_config import (LOGIN_SCAN_MAX_EVENTS, LOGIN_SCAN_MIN_INTERVAL_SECONDS,
                                   LOGIN_SCAN_TIMEOUT_SECONDS, SSHD_LOG_NAME)
from service.ssh_key.ssh_key_vault_store import SCAN_STATE_LAST_RECORD_ID, SCAN_STATE_LAST_SCANNED_AT

logger = logging.getLogger(__name__)

UTC_TEXT_FORMAT = '%Y-%m-%dT%H:%M:%SZ'
# 출력 줄 2종: A<TAB>레코드ID<TAB>UTC시각<TAB>메시지 / M<TAB>마지막 레코드ID
# 한 번에 최신 N건까지만 (무작위 대입이 시간당 수만 건 > 밀린 양 전체를 읽으면 제한 시간 초과, 그 사이 접속은 건너뜀)
SCAN_SCRIPT_TEMPLATE = (
    "$ErrorActionPreference='Stop'; $last={last_record_id}; $max=$last; "
    "if ($last -gt 0) {{ $events = Get-WinEvent -LogName '{log_name}' -MaxEvents {max_events} "
    "-FilterXPath \"*[System[EventRecordID>$last]]\" -ErrorAction SilentlyContinue }} "
    "else {{ $events = Get-WinEvent -LogName '{log_name}' -MaxEvents {max_events} "
    "-ErrorAction SilentlyContinue }}; "
    "foreach ($e in $events) {{ if ($e.RecordId -gt $max) {{ $max = $e.RecordId }}; "
    "$p = $e.Properties[1].Value; if ($p -like 'Accepted publickey*') {{ "
    "\"A`t$($e.RecordId)`t$($e.TimeCreated.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'))`t$p\" }} }}; "
    "\"M`t$max\""
)
ACCEPTED_PATTERN = re.compile(r'^Accepted publickey for (\S+) from \S+ port \d+ ssh2: \S+ (SHA256:[A-Za-z0-9+/]+)')


def build_scan_script(last_record_id: int) -> str:
    return SCAN_SCRIPT_TEMPLATE.format(last_record_id=int(last_record_id), log_name=SSHD_LOG_NAME,
                                       max_events=LOGIN_SCAN_MAX_EVENTS)


def parse_scan_output(output_text: str, previous_record_id: int) -> tuple[list[tuple[str, str, str]], int]:
    """스캔 출력 > ([(지문, UTC 시각, 계정)], 마지막 레코드 ID)"""
    logins = []
    last_record_id = previous_record_id
    for line in output_text.splitlines():
        parts = line.rstrip('\r').split('\t')
        if parts[0] == 'M' and len(parts) == 2 and parts[1].isdigit():
            last_record_id = max(last_record_id, int(parts[1]))
        elif parts[0] == 'A' and len(parts) == 4:
            matched = ACCEPTED_PATTERN.match(parts[3])
            if matched:
                logins.append((matched.group(2), parts[2], matched.group(1)))
    return logins, last_record_id


def run_powershell(script: str) -> str:
    completed = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                               capture_output=True, timeout=LOGIN_SCAN_TIMEOUT_SECONDS)
    if completed.returncode != 0:
        raise OSError(f'powershell exit {completed.returncode}')
    return completed.stdout.decode('utf-8', errors='replace')


class SshdLoginScanner:
    def __init__(self, store, powershell_runner=run_powershell, is_supported=None, clock=None):
        self._store = store
        self._powershell_runner = powershell_runner
        self._is_supported = (os.name == 'nt') if is_supported is None else is_supported
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._running_lock = threading.Lock()

    def request_scan_if_stale(self) -> bool:
        """마지막 스캔이 오래됐으면 백그라운드 스캔 시작 > 시작했는지 (이미 실행 중이면 False)"""
        if not self._is_supported or not self._is_scan_stale():
            return False
        if not self._running_lock.acquire(blocking=False):
            return False
        threading.Thread(target=self._scan_in_background, name='sshd-login-scan', daemon=True).start()
        return True

    def scan_now(self) -> None:
        """한 번 스캔 (테스트·백그라운드 공통): 실패해도 목록은 그대로 동작"""
        state = self._store.get_scan_state()
        previous_record_id = int(state.get(SCAN_STATE_LAST_RECORD_ID) or 0)
        now_text = self._clock().strftime(UTC_TEXT_FORMAT)
        try:
            output_text = self._powershell_runner(build_scan_script(previous_record_id))
        except (OSError, subprocess.SubprocessError) as error:
            logger.warning('[ssh key] login scan failed : %s', type(error).__name__)
            self._store.mark_scanned(now_text)
            return
        logins, last_record_id = parse_scan_output(output_text, previous_record_id)
        self._store.record_logins(logins, last_record_id, now_text)

    def _scan_in_background(self) -> None:
        try:
            self.scan_now()
        except Exception:  # noqa: BLE001 - 백그라운드 스레드가 죽지 않게 기록만
            logger.exception('[ssh key] login scan crashed')
        finally:
            self._running_lock.release()

    def _is_scan_stale(self) -> bool:
        last_scanned_text = self._store.get_scan_state().get(SCAN_STATE_LAST_SCANNED_AT)
        if not last_scanned_text:
            return True
        last_scanned = datetime.strptime(last_scanned_text, UTC_TEXT_FORMAT).replace(tzinfo=timezone.utc)
        return self._clock() - last_scanned >= timedelta(seconds=LOGIN_SCAN_MIN_INTERVAL_SECONDS)
