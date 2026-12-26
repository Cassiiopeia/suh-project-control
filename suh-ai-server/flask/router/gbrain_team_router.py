"""
gbrain 팀 브레인 관리 API (#210): 관리 페이지 /admin/gbrain 의 팀 브레인 카드와 관제소 감시가 사용
nginx /api/flask/ X-API-Key 뒤에서 동작 (감시는 127.0.0.1:5000 직접), 만들기·제어는 감사 기록
만들기 응답에 새 쓰기 계정 비번이 실릴 수 있음 > Cache-Control: no-store, 감사 상세에는 이름만
실패 응답 = success false + error(해요체) + code + next_step (+ 만들기는 steps·failed_step), dry_run 은 감사 생략 (#226)
"""
import logging

from flask import Blueprint, jsonify, request

from config.gbrain_server_config import GBRAIN_LOG_DEFAULT_LINES
from router import ai_db_router
from service import audit_service
from service.audit_service import AuditAction, AuditCategory
from service.gbrain_server_service import GbrainServerError, GbrainServerService
from service.gbrain_team_brain_service import GbrainTeamBrainService
from service.gbrain_team_create_jobs import gbrain_team_create_jobs
from service.gbrain_team_errors import find_next_step
from util.audit_helper import audited, client_info, set_audit_action, set_audit_detail, skip_audit

logger = logging.getLogger(__name__)

gbrain_team_bp = Blueprint('gbrain_team', __name__)

# 제어 행위 > (감사 행위, 성공 문구, 서비스 호출 메서드 이름): 개인 브레인과 같은 감사 행위 + 상세 brain
CONTROL_ACTIONS = {
    'start': (AuditAction.GBRAIN_START, '팀 브레인 서버를 시작했어요.', 'start_service'),
    'stop': (AuditAction.GBRAIN_STOP, '팀 브레인 서버를 중지했어요.', 'stop_service'),
    'restart': (AuditAction.GBRAIN_RESTART, '팀 브레인 서버를 재시작했어요.', 'restart_service'),
}


def build_default_service() -> GbrainTeamBrainService:
    # AI 서버 DB 서비스는 요청마다 새로 (ai_db_router 의 시험용 교체 지점을 그대로 따름)
    return GbrainTeamBrainService(ai_db_service_factory=lambda: ai_db_router._service())


# 테스트에서 가짜 서비스를 심는 지점
_service_factory = build_default_service


def set_service_factory(factory) -> None:
    global _service_factory
    _service_factory = factory or build_default_service


def _service() -> GbrainTeamBrainService:
    return _service_factory()


def _no_store(response, status_code):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return response, status_code


def _error_response(error: GbrainServerError, extra_fields=None):
    body = {'success': False, 'error': str(error), 'code': error.code, 'next_step': find_next_step(error.code),
            **(error.details or {}), **(extra_fields or {})}
    return _no_store(jsonify(body), error.status_code)


@gbrain_team_bp.route('/gbrain/teams', methods=['GET'])
def list_team_brains():
    """팀 브레인 목록 + 상태 (비번 없음)"""
    try:
        return _no_store(jsonify({'success': True, 'brains': _service().list_team_brains()}), 200)
    except GbrainServerError as error:
        return _error_response(error)


@gbrain_team_bp.route('/gbrain/teams/health', methods=['GET'])
def check_team_brains_health():
    """관제소 감시 전용: 전부 정상 200, 하나라도 응답 없음 503 (services.yml gbrain-team-brains)"""
    try:
        health = _service().check_health()
    except GbrainServerError as error:
        return _error_response(error)
    return jsonify({'success': health['is_healthy'], **health}), 200 if health['is_healthy'] else 503


@gbrain_team_bp.route('/gbrain/teams', methods=['POST'])
@audited(AuditCategory.GBRAIN, AuditAction.GBRAIN_TEAM_CREATE)
def create_team_brain():
    """팀 브레인 만들기 (다시 눌러도 같은 결과), 새 쓰기 계정 비번은 이 응답에만, dry_run true 면 계획만"""
    body = request.get_json(silent=True) or {}
    project = body.get('project')
    writer_password = body.get('writer_password') or None
    dry_run = body.get('dry_run', False)
    # dry_run 은 bool 만 (문자열 "true" 를 실제 만들기로 받지 않음)
    if not isinstance(dry_run, bool):
        skip_audit()
        error = GbrainServerError('dry_run 은 true 나 false 로 보내 주세요', 'invalid_dry_run', 400)
        return _error_response(error, {'steps': {}})
    if dry_run:
        return _plan_team_brain(project, writer_password)
    set_audit_detail({'project': str(project)[:32], 'has_writer_password': writer_password is not None})
    if body.get('background') is True:
        return _start_create_job(project, writer_password)
    try:
        created = _service().create_team_brain(project, writer_password)
    except GbrainServerError as error:
        details = error.details or {}
        set_audit_detail({'steps': details.get('steps'), 'failed_step': details.get('failed_step'), 'code': error.code})
        return _error_response(error)
    set_audit_detail({'steps': created['steps'], 'port': created['brain']['port']})
    return _no_store(jsonify({'success': True, **created}), 200)


def _start_create_job(project, writer_password):
    """화면용: 바로 202 + 작업 상태, 감사는 작업이 끝난 뒤 결과로 1회"""
    skip_audit()
    requester = client_info()
    user_agent = request.headers.get('User-Agent')
    try:
        service = _service()
        service.validate_project(project)
        job = gbrain_team_create_jobs.start(
            project, lambda on_progress: service.create_team_brain(project, writer_password, on_progress),
            lambda finished: _record_create_job(finished, requester, user_agent))
    except GbrainServerError as error:
        return _error_response(error)
    return _no_store(jsonify({'success': True, 'job': job}), 202)


def _record_create_job(job, requester, user_agent):
    """요청 밖(작업 스레드)의 감사 기록: 비번은 넣지 않음"""
    result, error = job['result'] or {}, job['error'] or {}
    detail = {'project': job['project'], 'steps': result.get('steps') or error.get('steps')}
    if error:
        detail.update(failed_step=error.get('failed_step'), code=error.get('code'))
    else:
        detail['port'] = result['brain']['port']
    audit_service.record(AuditCategory.GBRAIN, AuditAction.GBRAIN_TEAM_CREATE, requester['actor_ip'], detail,
                         client_ip=requester['client_ip'], proxy_chain=requester['proxy_chain'],
                         user_agent=user_agent, success=job['state'] == 'succeeded')


@gbrain_team_bp.route('/gbrain/teams/create-job', methods=['GET'])
def get_create_job():
    """지금 만들기 작업 (없으면 null). 확인 전까지 새 쓰기 계정 비번이 실림 > no-store"""
    return _no_store(jsonify({'success': True, 'job': gbrain_team_create_jobs.read()}), 200)


@gbrain_team_bp.route('/gbrain/teams/create-job/<job_id>/ack', methods=['POST'])
def acknowledge_create_job(job_id):
    """결과 확인: 작업 기록과 비번을 메모리에서 지움"""
    return _no_store(jsonify({'success': gbrain_team_create_jobs.acknowledge(job_id)}), 200)


def _plan_team_brain(project, writer_password):
    """dry_run: 바뀌는 것이 없어 감사 생략, 응답·오류 모두 dry_run true 를 실음"""
    skip_audit()
    try:
        planned = _service().plan_team_brain(project, writer_password)
    except GbrainServerError as error:
        return _error_response(error, {'dry_run': True})
    return _no_store(jsonify({'success': True, **planned}), 200)


@gbrain_team_bp.route('/gbrain/teams/<project>/status', methods=['GET'])
def get_team_brain_status(project):
    try:
        service = _service()
        instance = service.find_instance(project)
        return _no_store(jsonify({'success': True, **service.describe(instance)}), 200)
    except GbrainServerError as error:
        return _error_response(error)


@gbrain_team_bp.route('/gbrain/teams/<project>/logs', methods=['GET'])
def get_team_brain_logs(project):
    try:
        lines = int(request.args.get('lines', GBRAIN_LOG_DEFAULT_LINES))
    except ValueError:
        return jsonify({'success': False, 'error': 'lines 는 정수여야 해요', 'code': 'invalid_lines'}), 400
    try:
        instance = _service().find_instance(project)
        return jsonify({'success': True, 'logs': GbrainServerService.for_instance(instance).read_logs(lines)}), 200
    except GbrainServerError as error:
        return _error_response(error)


@gbrain_team_bp.route('/gbrain/teams/<project>/control/<action>', methods=['POST'])
@audited(AuditCategory.GBRAIN)
def control_team_brain(project, action):
    if action not in CONTROL_ACTIONS:
        return jsonify({'success': False, 'error': '지원하지 않는 제어예요', 'code': 'invalid_action'}), 400
    try:
        instance = _service().find_instance(project)
    except GbrainServerError as error:
        return _error_response(error)
    audit_action, summary, method_name = CONTROL_ACTIONS[action]
    set_audit_action(audit_action)
    set_audit_detail({'brain': instance.brain_id, 'service_name': instance.service_name})
    if not getattr(GbrainServerService.for_instance(instance), method_name)():
        return jsonify({'success': False, 'error': f'팀 브레인 서버 {action} 을 끝내지 못했어요 (서버 로그를 확인해 주세요)',
                        'code': 'control_failed'}), 500
    return jsonify({'success': True, 'summary': summary}), 200
