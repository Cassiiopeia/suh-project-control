"""test_admin_router.py — 어드민 페이지 렌더 및 no-emoji 검증"""
import os
import re
from pathlib import Path
import pytest
from flask import Flask

EMOJI_RE = re.compile('[\U0001F300-\U0001FAFF☀-➿]')

TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), '..', 'templates', 'admin')


def sidebar_slugs():
    """base.html 사이드바의 /admin/<slug> 링크 목록 (대시보드 자신은 제외)"""
    with open(os.path.join(TEMPLATE_DIR, 'base.html'), encoding='utf-8') as f:
        return sorted(set(re.findall(r'\{\{ root \}\}/admin/([a-z-]+)', f.read())))


@pytest.fixture
def client():
    from router.admin_router import admin_bp
    template_dir = os.path.join(os.path.dirname(__file__), '..', 'templates')
    app = Flask(__name__, template_folder=template_dir)
    app.register_blueprint(admin_bp)
    return app.test_client()


def test_dashboard_renders_with_shell(client):
    resp = client.get('/admin')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert '대시보드' in body
    assert 'drawer' in body
    assert 'data-lucide' in body


def test_palworld_page_renders_guide_and_tabs(client):
    resp = client.get('/admin/palworld')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert '게임 접속 방법' in body
    assert 'palworld-log-viewer' in body
    assert 'confirm-modal' in body


def test_flask_logs_page_renders(client):
    resp = client.get('/admin/logs')
    assert resp.status_code == 200
    assert 'Flask 서버 로그' in resp.get_data(as_text=True)


def test_models_page_renders(client):
    resp = client.get('/admin/models')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert '모델 관리' in body
    assert 'installed-body' in body
    assert 'bench-run' in body
    assert 'delete-modal' in body


def test_tts_page_renders(client):
    resp = client.get('/admin/tts')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'TTS 관리' in body
    assert 'engine-cards' in body
    assert 'tts-run' in body
    assert 'logs-modal' in body


def test_sunshine_page_renders(client):
    resp = client.get('/admin/sunshine')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'Sunshine' in body
    assert 'pin-submit' in body
    assert 'clients-body' in body
    assert 'unpair-modal' in body
    assert 'session-close' in body


def test_api_docs_page_renders_iframe(client):
    resp = client.get('/admin/api-docs')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'API 문서' in body
    assert '<iframe' in body
    # root(`..`)는 이미 /api/flask 까지 올라간 프리픽스라 /api/flask 를 다시 붙이면
    # /api/flask/api/flask/... 로 중복돼 nginx 공개 경로 화이트리스트에 걸리지 않아 401이 난다.
    assert '../docs/swagger/' in body
    assert '/api/flask/docs/swagger' not in body


def test_dashboard_cards_cover_all_sidebar_menus(client):
    """사이드바 메뉴 전 항목이 대시보드 바로가기 카드로 존재해야 한다.

    목록을 여기 하드코딩하면 메뉴가 늘어날 때 테스트가 같이 낡아 누락을 못 잡는다
    (실제로 Ollama 관리·감사로그 카드가 빠진 채 오래 통과했다). 사이드바에서 직접 읽는다.
    """
    body = client.get('/admin').get_data(as_text=True)
    # 대시보드 자신이 /admin 이므로 카드는 형제 경로여야 한다.
    # './admin/X'로 두면 /admin/admin/X 가 되어 404 (실측 확인).
    for slug in sidebar_slugs():
        assert f'href="./{slug}"' in body, f'대시보드에 ./{slug} 카드가 없음'


def test_no_emoji_icons_on_any_admin_page(client):
    for path in ['/admin'] + [f'/admin/{s}' for s in sidebar_slugs()]:
        body = client.get(path).get_data(as_text=True)
        match = EMOJI_RE.search(body)
        assert not match, f'{path} 에 이모지가 남아있음: {match.group() if match else ""}'


def test_claude_login_page_renders(client):
    resp = client.get('/admin/claude-login')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'Claude 로그인' in body
    assert 'claude-login.js' in body
    assert 'claude-login-accounts.js' in body
    # 탭 2개: 코드 받기 카드 영역 / 계정 관리 표·추가 창
    assert 'code-cards' in body
    assert 'account-rows' in body
    assert 'account-modal' in body
    assert not EMOJI_RE.search(body)


def test_menu_has_claude_login_link(client):
    body = client.get('/admin').get_data(as_text=True)
    assert 'admin/claude-login' in body


def test_control_page_renders(client):
    resp = client.get('/admin/control')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert '관제소' in body
    assert 'control.js' in body
    assert 'control-summary' in body
    assert 'control-service-table' in body
    assert 'control-maintenance-form' in body
    assert 'control-registry-error' in body
    assert 'control-manage-event-kinds.js' in body
    assert not EMOJI_RE.search(body)


def test_menu_has_control_link_with_radar_icon(client):
    body = client.get('/admin').get_data(as_text=True)
    assert 'admin/control' in body
    assert 'data-lucide="radar"' in body


def test_ai_db_page_renders(client):
    resp = client.get('/admin/ai-db')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'AI 서버 DB' in body
    assert 'ai-db.js' in body
    assert 'secret-modal' in body
    assert 'delete-confirm-name' in body


def test_ai_db_page는_팀원_읽기_권한_대신_팀_브레인_토큰으로_안내한다(client):
    """#218: 팀원 DB 직접 읽기 권한 화면 제거 > gbrain 화면 팀 브레인 토큰 안내"""
    body = client.get('/admin/ai-db').get_data(as_text=True)
    assert '팀원은 읽기 권한으로' not in body
    assert '팀 브레인 읽기 전용 토큰' in body
    assert 'data-gbrain-page-url=' in body and '/admin/gbrain' in body
    script = (Path(__file__).resolve().parent.parent / 'static' / 'js' / 'ai-db.js').read_text(encoding='utf-8')
    for removed_text in ('gbrain-grant-reader', 'gbrain-revoke-reader', '/gbrain/readers/', '팀원 읽기 권한 주기'):
        assert removed_text not in script


def test_ai_credit_page_renders(client):
    """#236: AI 크레딧 장부 화면 (요약·카드 영역, 창 4개, 스크립트 3개)"""
    resp = client.get('/admin/ai-credit')
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert 'AI 크레딧' in body
    for element_id in ('credit-summary', 'account-cards', 'account-modal', 'balance-modal',
                       'history-modal', 'delete-modal', 'collector-rows', 'collector-run', 'session-modal'):
        assert f'id="{element_id}"' in body
    for script_name in ('ai-credit-common.js', 'ai-credit.js', 'ai-credit-forms.js', 'ai-credit-collector.js'):
        assert script_name in body
    assert not EMOJI_RE.search(body)


def test_ai_credit_scripts_use_authenticated_fetch_only():
    """flask/CLAUDE.md: 관리 화면 JS 는 apiFetch 만 사용 (네이티브 fetch 는 X-API-Key 누락 > 401)"""
    script_dir = Path(__file__).resolve().parent.parent / 'static' / 'js'
    for script_name in ('ai-credit-common.js', 'ai-credit.js', 'ai-credit-forms.js', 'ai-credit-collector.js'):
        script = (script_dir / script_name).read_text(encoding='utf-8')
        assert not re.search(r'(?<![A-Za-z])fetch\(', script), f'{script_name} 에 네이티브 fetch 사용'
