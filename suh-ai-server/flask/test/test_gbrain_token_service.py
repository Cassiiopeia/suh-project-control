"""GbrainTokenService: 소유자 로그인·세션 재사용, 목록 요약, 발급 검증, 폐기 확인 (gbrain HTTP 는 가짜)"""
import logging

import pytest

from config import gbrain_server_config
from service import gbrain_token_service as module
from service.gbrain_server_service import GbrainServerError
from service.gbrain_token_service import GbrainTokenService

ADMIN_TOKEN = 'A' * 43
SESSION_ID = 'f' * 64
MINTED_SECRET = 'gbrain_' + 'x' * 40
ACTIVE_ID = '11111111-2222-3333-4444-555555555555'
REVOKED_ID = '66666666-7777-8888-9999-000000000000'
NEW_ID = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, cookies=None):
        self.status_code = status_code
        self._json_data = json_data
        self.cookies = cookies or {}

    def json(self):
        if self._json_data is None:
            raise ValueError('no json')
        return self._json_data


class FakeGbrain:
    """gbrain 소유자 API 흉내: 로그인 > 세션 쿠키, api-keys 목록·발급·폐기"""

    def __init__(self):
        self.tokens = [
            {'id': ACTIVE_ID, 'name': 'claude-code-mac-public', 'created_at': '2026-11-22T00:00:00Z',
             'last_used_at': '2026-11-22T01:00:00Z', 'status': 'active', 'scopes': ['read', 'write'],
             'token_hash': 'must-not-leak'},
            {'id': REVOKED_ID, 'name': 'old-device', 'created_at': '2026-11-21T00:00:00Z',
             'last_used_at': None, 'status': 'revoked', 'scopes': ['read']},
        ]
        self.login_count = 0
        self.requests = []
        self.is_admin_token_accepted = True
        self.expire_session_once = False
        self.mint_status = 200
        self.mint_body = None
        self.is_revoke_applied = True

    def post(self, url, json=None, timeout=None):
        assert url.endswith('/admin/login')
        if not self.is_admin_token_accepted or json.get('token') != ADMIN_TOKEN:
            return FakeResponse(401, {'error': 'rejected'})
        self.login_count += 1
        return FakeResponse(200, {'status': 'authenticated'}, cookies={'gbrain_admin': SESSION_ID})

    def request(self, method, url, json=None, headers=None, timeout=None):
        self.requests.append((method, url.split('3131')[1], json, headers))
        if self.expire_session_once:
            self.expire_session_once = False
            return FakeResponse(401, {'error': 'Session expired'})
        assert headers == {'Cookie': f'gbrain_admin={SESSION_ID}'}
        if method == 'GET':
            return FakeResponse(200, self.tokens)
        if url.endswith('/api-keys'):
            if self.mint_status != 200:
                return FakeResponse(self.mint_status, {'error': {'message': 'Unknown scope "x".'}})
            return FakeResponse(200, self.mint_body or {'id': NEW_ID, 'name': json['name'], 'token': MINTED_SECRET})
        if url.endswith('/api-keys/revoke'):
            return FakeResponse(200, {'id': json['id'], 'revoked': self.is_revoke_applied})
        raise AssertionError(url)


@pytest.fixture
def fake_gbrain(tmp_path, monkeypatch):
    token_path = tmp_path / 'admin-token'
    token_path.write_text(ADMIN_TOKEN + '\n', encoding='utf-8')
    monkeypatch.setattr(gbrain_server_config, 'GBRAIN_ADMIN_TOKEN_FILE', str(token_path))
    fake = FakeGbrain()
    monkeypatch.setattr(module.requests, 'post', fake.post)
    monkeypatch.setattr(module.requests, 'request', fake.request)
    return fake


@pytest.fixture
def service():
    return GbrainTokenService(server_url='http://127.0.0.1:3131')


def test_발급은_원문을_한_번_돌려주고_로그에_남기지_않는다(service, fake_gbrain, caplog):
    caplog.set_level(logging.DEBUG)
    created = service.create_token('work-macbook', 'read_only')

    assert created['secret'] == MINTED_SECRET
    assert created['token'] == {'id': NEW_ID, 'name': 'work-macbook', 'scopes': ['read']}
    assert fake_gbrain.requests[-1][2] == {'name': 'work-macbook', 'scopes': ['read']}
    assert MINTED_SECRET not in caplog.text and ADMIN_TOKEN not in caplog.text and SESSION_ID not in caplog.text


def test_형식_밖_발급_응답은_원문을_내보내지_않는다(service, fake_gbrain):
    fake_gbrain.mint_body = {'id': 'not-a-uuid', 'token': MINTED_SECRET}
    with pytest.raises(GbrainServerError) as error:
        service.create_token('work-macbook', 'read_write')
    assert error.value.code == 'invalid_mint_response'
    assert MINTED_SECRET not in str(error.value)
