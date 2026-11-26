"""
AI 크레딧 장부 API (#236): 항목 목록·추가·수정·삭제, 잔액 기록, 변경 이력
관리 페이지 /admin/ai-credit 가 사용, 상태 변경 4종은 감사 기록
"""
from flask import Blueprint, jsonify, request

from service import ai_credit_service
from service.ai_credit_repository import DuplicateAiCreditAccountError
from service.audit_database_executor import AuditDatabaseUnavailableError
from service.audit_service import AuditAction, AuditCategory
from util.audit_helper import audited, set_audit_detail

ai_credit_bp = Blueprint('ai_credit', __name__)

# 감사 상세에 이름만 남기는 수정 가능 항목
UPDATABLE_FIELD_NAMES = ('provider', 'display_name', 'billing_page_url', 'low_balance_threshold_amount', 'memo')
# 서비스 예외 > (HTTP 상태, error 코드) — 화면 문구는 ai-credit-common.js ERROR_LABELS
ERROR_RESPONSES = {
    ai_credit_service.AiCreditAccountNotFoundError: (404, 'account_not_found'),
    DuplicateAiCreditAccountError: (409, 'duplicate_account'),
    AuditDatabaseUnavailableError: (503, 'store_unavailable'),
}


@ai_credit_bp.errorhandler(ai_credit_service.AiCreditValidationError)
def handle_validation_error(error):
    return jsonify({'error': error.reason}), 400


def _register_error_responses():
    """ERROR_RESPONSES 예외 > JSON 오류 응답 (감사 데코레이터가 실패 기록 후 다시 던진 예외 포함)"""
    for exception_type, (status, error_code) in ERROR_RESPONSES.items():
        def handler(_error, status=status, error_code=error_code):
            return jsonify({'error': error_code}), status
        ai_credit_bp.register_error_handler(exception_type, handler)


_register_error_responses()


def _read_body() -> dict:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


@ai_credit_bp.route('/ai-credit/accounts', methods=['GET'])
def list_accounts():
    """항목 목록 + 통화별 합계 + 화면 선택지"""
    return jsonify(ai_credit_service.describe_ledger()), 200


@ai_credit_bp.route('/ai-credit/accounts', methods=['POST'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_ACCOUNT_CREATE)
def create_account():
    body = _read_body()
    set_audit_detail({'display_name': body.get('display_name'), 'provider': body.get('provider')})
    account = ai_credit_service.create_account(body)
    set_audit_detail({'account_id': account['id'], 'display_name': account['display_name']})
    return jsonify(account), 201


@ai_credit_bp.route('/ai-credit/accounts/<int:account_id>', methods=['PUT'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_ACCOUNT_UPDATE)
def update_account(account_id):
    """전달된 항목만 수정"""
    body = _read_body()
    set_audit_detail({'account_id': account_id,
                      'changed_fields': sorted(name for name in UPDATABLE_FIELD_NAMES if name in body)})
    account = ai_credit_service.update_account(account_id, body)
    set_audit_detail({'display_name': account['display_name']})
    return jsonify(account), 200


@ai_credit_bp.route('/ai-credit/accounts/<int:account_id>', methods=['DELETE'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_ACCOUNT_DELETE)
def delete_account(account_id):
    """항목 + 변경 이력 삭제"""
    set_audit_detail({'account_id': account_id})
    account = ai_credit_service.delete_account(account_id)
    set_audit_detail({'display_name': account['display_name']})
    return jsonify(account), 200


@ai_credit_bp.route('/ai-credit/accounts/<int:account_id>/balance', methods=['POST'])
@audited(AuditCategory.AI_CREDIT, AuditAction.AI_CREDIT_BALANCE_RECORD)
def record_balance(account_id):
    """결제 화면에서 확인한 남은 금액 기록 (확인 시각 갱신 + 이력 1건)"""
    body = _read_body()
    set_audit_detail({'account_id': account_id})
    result = ai_credit_service.record_balance(account_id, body.get('remaining_amount'), body.get('memo'))
    account = result['account']
    set_audit_detail({'display_name': account['display_name'], 'currency_code': account['currency_code'],
                      'previous_amount': result['previous_amount'],
                      'remaining_amount': account['remaining_amount']})
    return jsonify(result), 200


@ai_credit_bp.route('/ai-credit/accounts/<int:account_id>/history', methods=['GET'])
def balance_history(account_id):
    """항목별 잔액 변경 이력 (최근부터)"""
    return jsonify({'history': ai_credit_service.list_balance_history(account_id)}), 200
