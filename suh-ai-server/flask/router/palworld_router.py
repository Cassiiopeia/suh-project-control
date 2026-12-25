"""
Palworld server management router
"""
from flask import Blueprint, request, jsonify
from service.palworld_service import PalworldService, ServerRunningError
from service.palworld_metrics_history import metrics_history
from service import audit_service
from service import palworld_updater
from service.audit_service import AuditCategory, AuditAction
from util.audit_helper import audited, client_info, set_audit_detail, skip_audit
import logging

logger = logging.getLogger(__name__)

palworld_bp = Blueprint('palworld', __name__)
palworld_service = PalworldService()

_SENSITIVE_SETTING_KEYS = {'ServerPassword', 'AdminPassword'}


@palworld_bp.route('/palworld/status', methods=['GET'])
def status():
    """서버 상태 + 접속자 + 메트릭 통합 조회"""
    try:
        return jsonify(palworld_service.get_status()), 200
    except Exception as e:
        logger.error(f"Status error: {str(e)}")
        return jsonify({'error': str(e)}), 500


def _control(action_name):
    try:
        with palworld_updater.server_control():
            getattr(palworld_service, action_name)()
    except palworld_updater.UpdateInProgressError as e:
        return jsonify({'success': False, 'error': str(e)}), 409
    except Exception as e:
        logger.error(f"{action_name} error: {str(e)}")
        return jsonify({'success': False, 'error': str(e)}), 500
    return jsonify({'success': True, 'action': action_name}), 200


@palworld_bp.route('/palworld/start', methods=['POST'])
@audited(AuditCategory.PALWORLD, AuditAction.SERVER_START)
def start():
    """서버 시작"""
    return _control('start')


@palworld_bp.route('/palworld/stop', methods=['POST'])
@audited(AuditCategory.PALWORLD, AuditAction.SERVER_STOP)
def stop():
    """서버 중지"""
    return _control('stop')


@palworld_bp.route('/palworld/restart', methods=['POST'])
@audited(AuditCategory.PALWORLD, AuditAction.SERVER_RESTART)
def restart():
    """서버 재시작"""
    return _control('restart')


@palworld_bp.route('/palworld/settings', methods=['GET'])
def get_settings():
    """PalWorldSettings.ini 조회"""
    try:
        return jsonify(palworld_service.get_settings()), 200
    except FileNotFoundError as e:
        return jsonify({'error': str(e)}), 404
    except Exception as e:
        logger.error(f"Settings read error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@palworld_bp.route('/palworld/settings', methods=['PUT'])
@audited(AuditCategory.PALWORLD, AuditAction.SETTINGS_UPDATE)
def put_settings():
    """PalWorldSettings.ini 수정. 서버 가동 중이면 즉시 반영 대신 pending에 보관하고
    재시작/중지 시 적용된다(응답의 applied=False)."""
    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'JSON body required'}), 400
    try:
        # before = 현재 ini 값에 기존 pending을 오버레이한 "체감상 현재값".
        # 실행 중 저장이 반복될 때도 감사 diff가 이전 pending과의 차이를 정확히 보여준다.
        before = {}
        try:
            snapshot = palworld_service.get_settings()
            before = {**snapshot.get('settings', {}), **snapshot.get('pending', {})}
        except Exception:
            pass  # 이전 값 조회 실패는 감사 diff만 비게 할 뿐 수정은 진행
        result = palworld_service.update_settings(data)
        applied = result.get('applied', True)
        # applied=True: ini에 즉시 반영됐으므로 result['settings'](ini 파싱값, quote 포함)와 비교.
        # applied=False: pending에 보관됐으므로 result['pending'](요청 원본값)과 비교.
        # 두 경우 모두 before/after를 같은 표현 형식끼리 맞춰야 quote 유무로 인한
        # 오탐 diff(예: '"Old"' vs 'Old')를 피할 수 있다.
        after = result['settings'] if applied else result.get('pending', {})
        changed = {}
        for key in data:
            if key not in after:
                continue
            after_value = after[key]
            if before.get(key) != after_value:
                if key in _SENSITIVE_SETTING_KEYS:
                    changed[key] = {'from': '***', 'to': '***'}
                else:
                    changed[key] = {'from': before.get(key), 'to': after_value}
        if changed:
            set_audit_detail({'changed': changed, 'applied': applied})
        else:
            skip_audit()  # 실변경 없는 저장은 감사 잡음이라 기록하지 않는다
        return jsonify(result), 200
    except ServerRunningError as e:
        return jsonify({'error': str(e)}), 409
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.error(f"Settings write error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@palworld_bp.route('/palworld/guide', methods=['GET'])
def guide():
    """게임 접속 가이드 정보 (공개 주소 + ini 실제 설정값)"""
    try:
        return jsonify(palworld_service.get_guide_info()), 200
    except Exception as e:
        logger.error(f"Guide error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@palworld_bp.route('/palworld/history', methods=['GET'])
def history():
    """메트릭 시계열 히스토리 (FPS·접속자·프레임타임 추이 그래프용)"""
    try:
        limit = int(request.args.get('limit', 120))
    except ValueError:
        return jsonify({'error': 'limit must be an integer'}), 400
    limit = max(1, min(limit, 720))
    try:
        return jsonify({'points': metrics_history.history(limit)}), 200
    except Exception as e:
        logger.error(f"History read error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@palworld_bp.route('/palworld/logs', methods=['GET'])
def logs():
    """서버 로그 tail (source: audit|events|game|stdout|stderr|flask)"""
    try:
        lines = int(request.args.get('lines', 200))
    except ValueError:
        return jsonify({'error': 'lines must be an integer'}), 400
    try:
        source = request.args.get('source', 'game')
        if source == 'audit':
            return jsonify(audit_service.list_logs(lines)), 200
        hide_noise = request.args.get('hide_noise', 'false').lower() in ('1', 'true', 'yes')
        return jsonify(palworld_service.tail_logs(source, lines, hide_noise)), 200
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    except Exception as e:
        logger.error(f"Log read error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@palworld_bp.route('/palworld/backups', methods=['GET'])
def list_backups():
    """백업 목록"""
    try:
        return jsonify({'backups': palworld_service.list_backups()}), 200
    except Exception as e:
        logger.error(f"Backup list error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@palworld_bp.route('/palworld/backups', methods=['POST'])
@audited(AuditCategory.PALWORLD, AuditAction.BACKUP_CREATE)
def create_backup():
    """즉시 백업 실행"""
    try:
        result = palworld_service.create_backup()
        set_audit_detail({'name': result.get('name')})
        return jsonify(result), 200
    except FileNotFoundError as e:
        return jsonify({'error': str(e)}), 404
    except Exception as e:
        logger.error(f"Backup create error: {str(e)}")
        return jsonify({'error': str(e)}), 500


@palworld_bp.route('/palworld/update', methods=['POST'])
@audited(AuditCategory.PALWORLD, AuditAction.SERVER_UPDATE)
def update_server():
    """서버 바이너리 업데이트 시작 (백업→중지→steamcmd→시작, 백그라운드 실행)"""
    set_audit_detail({'trigger': 'manual'})
    if not palworld_updater.start_update('manual', client_info()['client_ip']):
        return jsonify({'error': '업데이트 또는 서버 제어가 진행 중입니다'}), 409
    return jsonify({'started': True}), 202


@palworld_bp.route('/palworld/update/status', methods=['GET'])
def update_status():
    """업데이트 진행 상태 + 버전 정보 + 출력 로그 (UI 폴링용)"""
    return jsonify(palworld_updater.get_state()), 200


@palworld_bp.route('/palworld/update/check', methods=['POST'])
@audited(AuditCategory.PALWORLD, AuditAction.SERVER_UPDATE_CHECK)
def update_check():
    """최신 빌드 즉시 확인 (동기 — steamcmd 조회로 수십 초 걸릴 수 있음)"""
    try:
        result = palworld_updater.check_for_update()
        set_audit_detail({
            'local_build': result.get('local_build'),
            'remote_build': result.get('remote_build'),
            'update_available': result.get('update_available')
        })
        return jsonify(result), 200
    except Exception as e:
        logger.error(f"Update check error: {str(e)}")
        return jsonify({'error': str(e)}), 500
