"""
Wake on LAN API — 관리 페이지 /admin/wake 가 사용
nginx /api/flask/ X-API-Key 뒤에서만 동작, 켜기·등록·수정·삭제는 감사 기록 (MAC·주소는 기록 안 함)
"""
from flask import Blueprint, jsonify, request

from service import wake_computer_service
from service.audit_database_executor import AuditDatabaseUnavailableError
from service.audit_service import AuditAction, AuditCategory
from service.wake_computer_repository import DuplicateWakeComputerError
from util.audit_helper import audited, set_audit_detail

wake_bp = Blueprint('wake', __name__)

# 서비스 예외 > (HTTP 상태, error 코드), 화면 문구는 wake.js ERROR_LABELS
ERROR_RESPONSES = {
    wake_computer_service.WakeComputerNotFoundError: (404, 'computer_not_found'),
    wake_computer_service.WakePacketSendError: (502, 'send_failed'),
    DuplicateWakeComputerError: (409, 'duplicate_name'),
    AuditDatabaseUnavailableError: (503, 'store_unavailable'),
}


@wake_bp.errorhandler(wake_computer_service.WakeComputerValidationError)
def handle_validation_error(error):
    return jsonify({'error': error.reason}), 400


def _register_error_responses():
    """ERROR_RESPONSES 예외 > JSON 오류 응답 (감사 데코레이터가 실패 기록 후 다시 던진 예외 포함)"""
    for exception_type, (status, error_code) in ERROR_RESPONSES.items():
        def handler(_error, status=status, error_code=error_code):
            return jsonify({'error': error_code}), status
        wake_bp.register_error_handler(exception_type, handler)


_register_error_responses()


def _read_body() -> dict:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


@wake_bp.route('/wake/computers', methods=['GET'])
def list_computers():
    return jsonify({'computers': wake_computer_service.list_computers(),
                    'boot_wait_seconds': wake_computer_service.BOOT_WAIT_SECONDS}), 200


@wake_bp.route('/wake/computers', methods=['POST'])
@audited(AuditCategory.WAKE_ON_LAN, AuditAction.WAKE_COMPUTER_CREATE)
def create_computer():
    computer = wake_computer_service.create_computer(_read_body())
    set_audit_detail({'computer_id': computer['id'], 'name': computer['name']})
    return jsonify(computer), 201


@wake_bp.route('/wake/computers/<int:computer_id>', methods=['PUT'])
@audited(AuditCategory.WAKE_ON_LAN, AuditAction.WAKE_COMPUTER_UPDATE)
def update_computer(computer_id):
    set_audit_detail({'computer_id': computer_id})
    computer = wake_computer_service.update_computer(computer_id, _read_body())
    set_audit_detail({'name': computer['name']})
    return jsonify(computer), 200


@wake_bp.route('/wake/computers/<int:computer_id>', methods=['DELETE'])
@audited(AuditCategory.WAKE_ON_LAN, AuditAction.WAKE_COMPUTER_DELETE)
def delete_computer(computer_id):
    set_audit_detail({'computer_id': computer_id})
    computer = wake_computer_service.delete_computer(computer_id)
    set_audit_detail({'name': computer['name']})
    return jsonify(computer), 200


@wake_bp.route('/wake/computers/<int:computer_id>/wake', methods=['POST'])
@audited(AuditCategory.WAKE_ON_LAN, AuditAction.WAKE_COMPUTER_WAKE)
def wake_computer(computer_id):
    set_audit_detail({'computer_id': computer_id})
    computer = wake_computer_service.wake(computer_id)
    set_audit_detail({'name': computer['name']})
    return jsonify(computer), 200


@wake_bp.route('/wake/computers/<int:computer_id>/state', methods=['GET'])
def computer_state(computer_id):
    """확인용 포트 접속 결과"""
    return jsonify(wake_computer_service.check_state(computer_id)), 200
