"""
SSH 키 관리 API (#238): 관리 페이지 /admin/ssh-keys 가 사용
nginx /api/flask/ X-API-Key 뒤에서만 동작, 모든 응답 Cache-Control: no-store
변경 요청은 JSON 본문만 받음 (다른 사이트 폼 전송 차단), 감사 기록은 지문·이름·용도만 (키 원문·암호문 없음)
비밀 키 원문은 서버로 오지 않음: 브라우저가 관리자 키로 암호화한 보관 암호문만 저장·반환
"""
from flask import Blueprint, jsonify, request

from service.audit_service import AuditAction, AuditCategory
from service.ssh_key import ssh_key_service as ssh_key_module
from service.ssh_key.ssh_key_errors import CODE_INVALID_REQUEST, SshKeyError
from util.audit_helper import audited, set_audit_detail

ssh_key_bp = Blueprint('ssh_key', __name__)

_service_instance = None


def _service():
    """운영 서비스 단일 객체 (테스트는 ssh_key_module.service_override 로 교체)"""
    global _service_instance
    override = getattr(ssh_key_module, 'service_override', None)
    if override is not None:
        return override
    if _service_instance is None:
        _service_instance = ssh_key_module.build_default_service()
    return _service_instance


def _no_store(response, status_code):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return response, status_code


def _error_response(error: SshKeyError):
    return _no_store(jsonify({'success': False, 'error': str(error), 'code': error.code}), error.status_code)


def _json_body() -> dict:
    """변경 요청 본문: Content-Type application/json 객체만"""
    if not request.is_json:
        raise SshKeyError('요청 형식이 맞지 않아요.', CODE_INVALID_REQUEST, 415)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise SshKeyError('요청 형식이 맞지 않아요.', CODE_INVALID_REQUEST)
    return body


@ssh_key_bp.route('/ssh-keys', methods=['GET'])
def list_keys():
    """등록 공개 키 목록 (이름·종류·지문·추가일·마지막 접속·보관 여부)"""
    try:
        listing = _service().list_keys()
    except SshKeyError as error:
        return _error_response(error)
    return _no_store(jsonify({'success': True, **listing}), 200)


@ssh_key_bp.route('/ssh-keys', methods=['POST'])
@audited(AuditCategory.SSH_KEY, AuditAction.SSH_KEY_ADD)
def add_key():
    """공개 키 등록 (+ 선택: 브라우저에서 암호화한 비밀 키 보관)"""
    try:
        body = _json_body()
        set_audit_detail({'label': str(body.get('label'))[:64], 'role': str(body.get('role'))[:16],
                          'has_vault': body.get('vault') is not None})
        created = _service().add_key(body.get('public_key'), body.get('label'), body.get('role'),
                                     vault=body.get('vault'), client_fingerprint=body.get('fingerprint'))
    except SshKeyError as error:
        set_audit_detail({'error_code': error.code})
        return _error_response(error)
    set_audit_detail({'fingerprint': created['fingerprint'], 'key_type': created['key_type']})
    return _no_store(jsonify({'success': True, 'key': created}), 200)


@ssh_key_bp.route('/ssh-keys', methods=['PATCH'])
@audited(AuditCategory.SSH_KEY, AuditAction.SSH_KEY_UPDATE)
def update_key():
    """이름·용도 변경"""
    try:
        body = _json_body()
        set_audit_detail({'fingerprint': str(body.get('fingerprint'))[:60]})
        updated = _service().update_key(body.get('fingerprint'), body.get('label'), body.get('role'))
    except SshKeyError as error:
        set_audit_detail({'error_code': error.code})
        return _error_response(error)
    set_audit_detail({'label': updated['label'], 'role': updated['role']})
    return _no_store(jsonify({'success': True, 'key': updated}), 200)


@ssh_key_bp.route('/ssh-keys', methods=['DELETE'])
@audited(AuditCategory.SSH_KEY, AuditAction.SSH_KEY_DELETE)
def delete_key():
    """지문으로 삭제 (마지막 키는 거부), 보관 암호문도 함께 삭제"""
    try:
        body = _json_body()
        set_audit_detail({'fingerprint': str(body.get('fingerprint'))[:60]})
        deleted = _service().delete_key(body.get('fingerprint'))
    except SshKeyError as error:
        set_audit_detail({'error_code': error.code})
        return _error_response(error)
    set_audit_detail({'label': deleted['label'], 'role': deleted['role']})
    return _no_store(jsonify({'success': True, 'key': deleted}), 200)


@ssh_key_bp.route('/ssh-keys/vault', methods=['GET'])
@audited(AuditCategory.SSH_KEY, AuditAction.SSH_KEY_VAULT_DOWNLOAD)
def get_vault():
    """보관 암호문 받기 (브라우저가 관리자 키로 풂), 받기 시도는 감사 기록"""
    fingerprint = request.args.get('fingerprint')
    set_audit_detail({'fingerprint': str(fingerprint)[:60]})
    try:
        vault = _service().get_vault(fingerprint)
    except SshKeyError as error:
        set_audit_detail({'error_code': error.code})
        return _error_response(error)
    return _no_store(jsonify({'success': True, **vault}), 200)


@ssh_key_bp.route('/ssh-keys/vault', methods=['PUT'])
@audited(AuditCategory.SSH_KEY, AuditAction.SSH_KEY_VAULT_REPLACE)
def replace_vault():
    """다시 잠그기: 관리자 키가 바뀐 뒤 브라우저가 새 키로 다시 암호화한 값으로 교체"""
    try:
        body = _json_body()
        set_audit_detail({'fingerprint': str(body.get('fingerprint'))[:60]})
        replaced = _service().replace_vault(body.get('fingerprint'), body.get('vault'))
    except SshKeyError as error:
        set_audit_detail({'error_code': error.code})
        return _error_response(error)
    return _no_store(jsonify({'success': True, **replaced}), 200)
