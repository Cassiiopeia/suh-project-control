"""
Wake on LAN 업무 규칙: 입력 검증 > 등록 관리 > 패킷 전송 > 켜짐 확인
"보냄"(sent)과 "켜짐 확인"(confirmed)은 별개, 확인용 포트가 없으면 전원 상태를 단정하지 않음
"""
import ipaddress
import logging
import re
import socket
from datetime import datetime, timezone

from service import wake_computer_repository as repository
from service import wake_on_lan_sender

logger = logging.getLogger(__name__)

NAME_MAX_LENGTH = 60
DEFAULT_WAKE_PORT = 9
MAC_PATTERN = re.compile(r'^[0-9A-Fa-f]{2}([:-])(?:[0-9A-Fa-f]{2}\1){4}[0-9A-Fa-f]{2}$')
# 도메인: 점으로 나눈 라벨, 마지막 라벨은 글자로 시작 (숫자만인 값은 IPv4 검사 대상)
DOMAIN_PATTERN = re.compile(r'^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z][A-Za-z0-9-]{0,61}$')

RESULT_SENT = 'sent'
RESULT_CONFIRMED = 'confirmed'
RESULT_NO_RESPONSE = 'no_response'
RESULT_SEND_FAILED = 'send_failed'
# 켜지기를 기다리는 시간 (초)
BOOT_WAIT_SECONDS = 180
CHECK_TIMEOUT_SECONDS = 2.0

STATE_ON = 'on'
STATE_NO_RESPONSE = 'no_response'
STATE_UNCHECKABLE = 'uncheckable'


class WakeComputerValidationError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class WakeComputerNotFoundError(Exception):
    pass


class WakePacketSendError(Exception):
    pass


def _read_port(value, reason: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).strip().isdigit():
        raise WakeComputerValidationError(reason)
    port = int(str(value).strip())
    if not 1 <= port <= 65535:
        raise WakeComputerValidationError(reason)
    return port


def _is_valid_host(host: str) -> bool:
    try:
        ipaddress.IPv4Address(host)
        return True
    except ValueError:
        return bool(DOMAIN_PATTERN.match(host))


def validate_computer(body: dict) -> dict:
    """요청 본문 > 저장 값 (MAC 은 대문자 콜론 표기)"""
    name = str(body.get('name') or '').strip()
    if not 1 <= len(name) <= NAME_MAX_LENGTH:
        raise WakeComputerValidationError('invalid_name')
    mac_address = str(body.get('mac_address') or '').strip()
    if not MAC_PATTERN.match(mac_address) or set(re.sub('[:-]', '', mac_address)) == {'0'}:
        raise WakeComputerValidationError('invalid_mac_address')
    host = str(body.get('host') or '').strip()
    if not _is_valid_host(host):
        raise WakeComputerValidationError('invalid_host')
    wake_port = body.get('wake_port')
    check_port = body.get('check_port')
    return {
        'name': name,
        'mac_address': mac_address.upper().replace('-', ':'),
        'host': host,
        'wake_port': DEFAULT_WAKE_PORT if wake_port in (None, '') else _read_port(wake_port, 'invalid_wake_port'),
        'check_port': None if check_port in (None, '') else _read_port(check_port, 'invalid_check_port'),
    }


def _describe(computer) -> dict:
    return {
        'id': computer.id,
        'name': computer.name,
        'mac_address': computer.mac_address,
        'host': computer.host,
        'wake_port': computer.wake_port,
        'check_port': computer.check_port,
        'last_woken_at': computer.last_woken_at.isoformat() if computer.last_woken_at else None,
        'last_wake_result': computer.last_wake_result,
    }


def _require(computer_id: int):
    computer = repository.find_computer(computer_id)
    if computer is None:
        raise WakeComputerNotFoundError(computer_id)
    return computer


def list_computers() -> list:
    return [_describe(computer) for computer in repository.list_computers()]


def create_computer(body: dict) -> dict:
    computer_id = repository.insert_computer(validate_computer(body))
    return _describe(_require(computer_id))


def update_computer(computer_id: int, body: dict) -> dict:
    if not repository.update_computer(computer_id, validate_computer(body)):
        raise WakeComputerNotFoundError(computer_id)
    return _describe(_require(computer_id))


def delete_computer(computer_id: int) -> dict:
    computer = _require(computer_id)
    repository.delete_computer(computer_id)
    return _describe(computer)


def wake(computer_id: int) -> dict:
    """패킷 전송 > 결과 기록 (sent / send_failed)"""
    computer = _require(computer_id)
    try:
        wake_on_lan_sender.send(computer.mac_address, computer.host, computer.wake_port)
    except OSError as error:
        logger.warning('wake packet send failed for computer %s: %s', computer.id, type(error).__name__)
        repository.record_wake(computer.id, RESULT_SEND_FAILED)
        raise WakePacketSendError(type(error).__name__) from error
    repository.record_wake(computer.id, RESULT_SENT)
    return _describe(_require(computer_id))


def _is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=CHECK_TIMEOUT_SECONDS):
            return True
    except OSError:
        return False


def check_state(computer_id: int) -> dict:
    """확인용 포트 접속 > 상태, 기다리던 켜기 결과가 있으면 confirmed / no_response 로 마감"""
    computer = _require(computer_id)
    if computer.check_port is None:
        return {'state': STATE_UNCHECKABLE, 'computer': _describe(computer)}
    state = STATE_ON if _is_port_open(computer.host, computer.check_port) else STATE_NO_RESPONSE
    if computer.last_wake_result == RESULT_SENT:
        waited_seconds = (datetime.now(timezone.utc) - computer.last_woken_at).total_seconds()
        result = None
        if state == STATE_ON:
            # 한참 뒤에 켜져 있는 것은 이번 켜기의 결과로 보지 않음
            result = RESULT_CONFIRMED if waited_seconds <= BOOT_WAIT_SECONDS * 2 else None
        elif waited_seconds > BOOT_WAIT_SECONDS:
            result = RESULT_NO_RESPONSE
        if result:
            repository.update_wake_result(computer.id, result)
            computer.last_wake_result = result
    return {'state': state, 'computer': _describe(computer)}
