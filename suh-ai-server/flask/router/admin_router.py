"""
Admin pages router - DaisyUI 관리자 페이지 렌더링
root: 페이지 깊이에 따른 상대경로 프리픽스 (nginx 프리픽스 뒤에서도 동작)
"""
import os

from flask import Blueprint, render_template

from config.ssh_key_config import describe_page_settings as describe_ssh_key_page_settings
from service.gbrain_instance import describe_naming_hints, describe_token_page_settings

admin_bp = Blueprint('admin', __name__)

# 정적 자산 캐시 버스팅: 템플릿에서 {{ asset('js/palworld.js') }} → 파일 수정시각 토큰.
# <script src="...palworld.js?v={{ asset('js/palworld.js') }}"> 처럼 써서, 배포로 파일이
# 바뀌면 URL이 달라져 브라우저가 새 파일을 받는다(하드리로드 불필요).
# 블루프린트에 붙여 이 페이지들을 서빙하는 어떤 앱에서도 asset()이 정의되게 한다.
_STATIC_ROOT = os.path.join(os.path.dirname(__file__), '..', 'static')


@admin_bp.app_context_processor
def _inject_asset_helper():
    def asset(rel_path):
        try:
            return str(int(os.path.getmtime(os.path.join(_STATIC_ROOT, rel_path))))
        except OSError:
            return '0'
    return {'asset': asset}


@admin_bp.route('/key-check', methods=['GET'])
def check_admin_key():
    """키 입력 창의 확인용: 관리자 키만 여기까지 옴 (키 검사는 nginx, /admin 아래는 공개라 밖에 둠)"""
    return '', 204


@admin_bp.route('/admin', methods=['GET'])
def dashboard():
    """관리 허브 대시보드"""
    return render_template('admin/dashboard.html', root='.', active='dashboard')


@admin_bp.route('/admin/palworld', methods=['GET'])
def palworld():
    """팰월드 서버 관리 페이지"""
    return render_template('admin/palworld.html', root='..', active='palworld')


@admin_bp.route('/admin/wake', methods=['GET'])
def wake():
    """컴퓨터 켜기 (Wake on LAN) 페이지"""
    return render_template('admin/wake.html', root='..', active='wake')


@admin_bp.route('/admin/audit', methods=['GET'])
def audit():
    """관리 행위 감사로그 페이지"""
    return render_template('admin/audit.html', root='..', active='audit')


@admin_bp.route('/admin/logs', methods=['GET'])
def flask_logs():
    """Flask 서버 로그 페이지"""
    return render_template('admin/logs.html', root='..', active='flask-logs')


@admin_bp.route('/admin/ollama-test', methods=['GET'])
def ollama_test():
    """Ollama Structured Output 테스트 페이지"""
    return render_template('admin/ollama-test.html', root='..', active='ollama-test')


@admin_bp.route('/admin/ollama', methods=['GET'])
def ollama():
    """Ollama 서비스 제어 및 모니터링 페이지"""
    return render_template('admin/ollama.html', root='..', active='ollama')


@admin_bp.route('/admin/sunshine', methods=['GET'])
def sunshine():
    """Sunshine(Moonlight) 원격 스트리밍 제어 페이지"""
    return render_template('admin/sunshine.html', root='..', active='sunshine')


@admin_bp.route('/admin/claude-login', methods=['GET'])
def claude_login():
    """Claude 로그인 6자리 코드 조회 페이지"""
    return render_template('admin/claude_login.html', root='..', active='claude-login')


@admin_bp.route('/admin/control', methods=['GET'])
def control():
    """관제소 서비스 감시 현황 페이지 (상태·장애·이벤트·점검 창·디스코드 동기화)"""
    return render_template('admin/control.html', root='..', active='control')


@admin_bp.route('/admin/ai-db', methods=['GET'])
def ai_db():
    """AI 서버 공용 PG 관리 페이지 (DB·계정·접속 권한)"""
    return render_template('admin/ai_db.html', root='..', active='ai-db')


@admin_bp.route('/admin/gbrain', methods=['GET'])
def gbrain():
    """gbrain HTTP 서버(MCP) 관리 페이지 (상태·제어·로그·관리자 화면 로그인·토큰·팀 브레인)"""
    return render_template('admin/gbrain.html', root='..', active='gbrain',
                           token_page_settings=describe_token_page_settings(), naming_hints=describe_naming_hints())


@admin_bp.route('/admin/ai-credit', methods=['GET'])
def ai_credit():
    """AI 크레딧 장부 페이지 (서비스별 남은 크레딧 수동 기록·이력)"""
    return render_template('admin/ai_credit.html', root='..', active='ai-credit')


@admin_bp.route('/admin/ssh-keys', methods=['GET'])
def ssh_keys():
    """AI 서버 SSH 키 관리 페이지 (공개 키 목록·새 키 만들기·보관 비밀 키 받기·삭제)"""
    return render_template('admin/ssh_keys.html', root='..', active='ssh-keys',
                           ssh_key_page_settings=describe_ssh_key_page_settings())


@admin_bp.route('/admin/models', methods=['GET'])
def models():
    """모델 관리 페이지 (HF 검색·다운로드·벤치마크)"""
    return render_template('admin/models.html', root='..', active='models')


@admin_bp.route('/admin/tts', methods=['GET'])
def tts():
    """TTS 엔진 관리 페이지 (설치·전환·테스트)"""
    return render_template('admin/tts.html', root='..', active='tts')


@admin_bp.route('/admin/api-docs', methods=['GET'])
def api_docs():
    """API 문서 페이지 - Swagger UI를 admin 레이아웃 안에 iframe으로 임베드"""
    return render_template('admin/api_docs.html', root='..', active='api-docs')
