"""
AI 크레딧 자동 수집 API (#237): 수집 상태, 지금 수집, 제공자별 세션 올리기·삭제
관리 페이지 /admin/ai-credit 가 사용, 응답·감사에 세션 내용 없음 (쿠키 개수만)
"""
from flask import Blueprint, jsonify, request

from service import ai_credit_collector_service as collector_service
from service.audit_database_executor import AuditDatabaseUnavailableError
from service.audit_service import AuditAction, AuditCategory
from util.audit_helper import audited, set_audit_detail

ai_credit_collector_bp = Blueprint('ai_credit_collector', __name__)

# 서비스 예외 > (HTTP 상태, error 코드) — 화면 문구는 ai-credit-common.js ERROR_LABELS
ERROR_RESPONSES = {
    collector_service.CollectorSecretNotConfiguredError: (400, 'secret_not_configured'),
    collector_service.CollectorSessionNotFoundError: (404, 'session_not_found'),
    AuditDatabaseUnavailableError: (503, 'store_unavailable'),
}


@ai_credit_collector_bp.errorhandler(collector_service.CollectorValidationError)
def handle_validation_error(error):
    return jsonify({'error': error.reason}), 400


def _register_error_responses():
    """ERROR_RESPONSES 예외 > JSON 오류 응답 (감사 데코레이터가 실패 기록 후 다시 던진 예외 포함)"""
    for exception_type, (status, error_code) in ERROR_RESPONSES.items():
        def handler(_error, status=status, error_code=error_code):
            return jsonify({'error': error_code}), status
        ai_credit_collector_bp.register_error_handler(exception_type, handler)


_register_error_responses()


@ai_credit_collector_bp.route('/ai-credit/collector', methods=['GET'])
def collector_status():
    """제공자별 세션·수집 상태 + 실행 중 여부"""
    return jsonify(collector_service.describe_collector()), 200


@ai_credit_collector_bp.route('/ai-credit/collector/run', methods=['POST'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_COLLECT_RUN)
def run_collection():
    """지금 수집 (백그라운드 시작, 결과는 상태 조회로 확인)"""
    is_started = collector_service.start_collection()
    set_audit_detail({'is_started': is_started})
    return jsonify({'is_started': is_started}), 202


@ai_credit_collector_bp.route('/ai-credit/collector/sessions/<provider_code>', methods=['PUT'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_SESSION_UPLOAD)
def upload_session(provider_code):
    """로그인된 브라우저 세션(storage state) 올리기: 제공자 도메인 쿠키만 암호화 저장"""
    body = request.get_json(silent=True)
    set_audit_detail({'provider': provider_code})
    saved = collector_service.save_session(provider_code, body.get('storage_state') if isinstance(body, dict) else None)
    set_audit_detail({'cookie_count': saved['cookie_count']})
    return jsonify(saved), 200


@ai_credit_collector_bp.route('/ai-credit/collector/sessions/<provider_code>', methods=['DELETE'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_SESSION_DELETE)
def delete_session(provider_code):
    set_audit_detail({'provider': provider_code})
    return jsonify(collector_service.delete_session(provider_code)), 200
