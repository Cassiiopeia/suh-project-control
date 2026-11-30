"""ssh_key_router: 응답 no-store, JSON 본문 요구, 에러 코드, 감사 기록에 키 원문·암호문 없음"""
import json

import pytest

from app import app as flask_app
from service.audit_service import AuditAction, AuditCategory
from service.ssh_key import ssh_key_service as ssh_key_module
from ssh_key_fixtures import build_service, fingerprint_of, make_ed25519_line, make_vault

MAC_LINE = make_ed25519_line(1, 'Cassiiopeia@github')


@pytest.fixture
def service(tmp_path, monkeypatch):
    built, _, _ = build_service(tmp_path, [MAC_LINE])
    monkeypatch.setattr(ssh_key_module, 'service_override', built, raising=False)
    return built


@pytest.fixture
def audit_calls(monkeypatch):
    from util import audit_helper
    calls = []

    def fake_record(category, action, actor_ip, detail=None, **kwargs):
        calls.append({'category': category, 'action': action, 'detail': detail, 'success': kwargs.get('success')})
        return True

    monkeypatch.setattr(audit_helper.audit_service, 'record', fake_record)
    return calls


@pytest.fixture
def client():
    flask_app.config['TESTING'] = True
    return flask_app.test_client()


def test_list_is_no_store(client, service):
    response = client.get('/ssh-keys')
    assert response.status_code == 200
    assert response.headers['Cache-Control'] == 'no-store'
    assert response.get_json()['keys'][0]['fingerprint'] == fingerprint_of(1)


def test_add_with_vault_audits_without_secrets(client, service, audit_calls):
    vault = make_vault()
    response = client.post('/ssh-keys', json={'public_key': make_ed25519_line(2), 'label': '새 노트북',
                                              'role': 'computer', 'vault': vault, 'fingerprint': fingerprint_of(2)})
    assert response.status_code == 200, response.get_json()
    assert response.headers['Cache-Control'] == 'no-store'
    assert audit_calls[-1]['category'] == AuditCategory.SSH_KEY
    assert audit_calls[-1]['action'] == AuditAction.SSH_KEY_ADD and audit_calls[-1]['success'] is True
    audit_text = json.dumps(audit_calls[-1]['detail'], ensure_ascii=False)
    assert fingerprint_of(2) in audit_text and '새 노트북' in audit_text
    assert vault['ciphertext'] not in audit_text and make_ed25519_line(2).split()[1] not in audit_text


def test_mutations_require_json(client, service):
    response = client.post('/ssh-keys', data='public_key=x', content_type='application/x-www-form-urlencoded')
    assert response.status_code == 415 and response.get_json()['code'] == 'SSHKEY-013'
    assert client.delete('/ssh-keys').status_code == 415


def test_private_key_rejected_with_code(client, service):
    response = client.post('/ssh-keys', json={'public_key': '-----BEGIN OPENSSH PRIVATE KEY-----\nabc',
                                              'label': '노트북'})
    assert response.status_code == 400 and response.get_json()['code'] == 'SSHKEY-002'


def test_delete_last_key_conflict_and_delete_flow(client, service, audit_calls):
    response = client.delete('/ssh-keys', json={'fingerprint': fingerprint_of(1)})
    assert response.status_code == 409 and response.get_json()['code'] == 'SSHKEY-008'
    assert audit_calls[-1]['success'] is False
    client.post('/ssh-keys', json={'public_key': make_ed25519_line(2), 'label': '두번째'})
    response = client.delete('/ssh-keys', json={'fingerprint': fingerprint_of(2)})
    assert response.status_code == 200 and audit_calls[-1]['action'] == AuditAction.SSH_KEY_DELETE


def test_vault_download_and_replace(client, service, audit_calls):
    client.post('/ssh-keys', json={'public_key': make_ed25519_line(2), 'label': '보관', 'vault': make_vault(),
                                   'fingerprint': fingerprint_of(2)})
    response = client.get('/ssh-keys/vault', query_string={'fingerprint': fingerprint_of(2)})
    assert response.status_code == 200 and response.headers['Cache-Control'] == 'no-store'
    assert response.get_json()['vault']['kdf_iterations'] == 600000
    assert audit_calls[-1]['action'] == AuditAction.SSH_KEY_VAULT_DOWNLOAD
    assert 'ciphertext' not in json.dumps(audit_calls[-1]['detail'])
    response = client.put('/ssh-keys/vault', json={'fingerprint': fingerprint_of(2), 'vault': make_vault()})
    assert response.status_code == 200
    missing = client.get('/ssh-keys/vault', query_string={'fingerprint': fingerprint_of(1)})
    assert missing.status_code == 404 and missing.get_json()['code'] == 'SSHKEY-010'


def test_bad_fingerprint_rejected(client, service):
    response = client.get('/ssh-keys/vault', query_string={'fingerprint': '../../etc'})
    assert response.status_code == 400 and response.get_json()['code'] == 'SSHKEY-013'


def test_admin_page_renders(client):
    response = client.get('/admin/ssh-keys')
    assert response.status_code == 200
    assert 'ssh-key-crypto.js' in response.get_data(as_text=True)
