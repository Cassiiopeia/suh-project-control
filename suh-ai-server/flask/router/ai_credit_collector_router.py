"""
AI 크레딧 자동 수집 API (#237): 수집 상태, 지금 수집, 계정별 다시 로그인·세션 올리기·삭제
관리 페이지 /admin/ai-credit 가 사용, 응답·감사에 세션 내용 없음 (쿠키 개수만)
"""
from flask import Blueprint, jsonify, request

from config.ai_credit_collector_config import ROW_PER_ACCOUNT_PROVIDER
from service import ai_credit_collector_service as collector_service
from service import ai_credit_login_service as login_service
from service import claude_login_account_service as account_service
from service.audit_database_executor import AuditDatabaseUnavailableError
from service.audit_service import AuditAction, AuditCategory
from util.audit_helper import audited, set_audit_detail

ai_credit_collector_bp = Blueprint('ai_credit_collector', __name__)

# 서비스 예외 > (HTTP 상태, error 코드) — 화면 문구는 ai-credit-common.js ERROR_LABELS
ERROR_RESPONSES = {
    collector_service.CollectorSecretNotConfiguredError: (400, 'secret_not_configured'),
    collector_service.CollectorSessionNotFoundError: (404, 'session_not_found'),
    account_service.AccountNotFoundError: (404, 'account_not_found'),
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
    """줄별 세션·수집 상태 + 진행 중인 로그인 단계"""
    described = collector_service.describe_collector()
    for row in described['providers']:
        row['login'] = login_service.get_job(row['provider'], row['account_id']) if row['can_log_in'] else None
    return jsonify(described), 200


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
    saved = collector_service.save_session(provider_code, body.get('storage_state') if isinstance(body, dict) else None,
                                           _read_account_id())
    set_audit_detail({'cookie_count': saved['cookie_count']})
    return jsonify(saved), 200


@ai_credit_collector_bp.route('/ai-credit/collector/sessions/<provider_code>', methods=['DELETE'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_SESSION_DELETE)
def delete_session(provider_code):
    set_audit_detail({'provider': provider_code, 'account_id': _read_account_id()})
    return jsonify(collector_service.delete_session(provider_code, _read_account_id())), 200


@ai_credit_collector_bp.route('/ai-credit/collector/logins/<int:account_id>', methods=['POST'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_SESSION_LOGIN)
def log_in_again(account_id):
    """다시 로그인 시작 (?provider=, 기본 Claude. 백그라운드, 단계는 상태 조회로 확인)"""
    provider = request.args.get('provider', default=ROW_PER_ACCOUNT_PROVIDER)
    is_started = login_service.start_login(provider, account_id)
    set_audit_detail({'provider': provider, 'account_id': account_id, 'is_started': is_started})
    return jsonify({'is_started': is_started}), 202


def _read_account_id() -> int:
    """?account_id= (없거나 숫자가 아니면 계정 없음)"""
    return request.args.get('account_id', default=0, type=int)
