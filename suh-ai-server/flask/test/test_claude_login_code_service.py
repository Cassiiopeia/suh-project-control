"""test_claude_login_code_service.py — 계정별 코드 작업 상태·만료·감사·열람 중복 제거·동시 계정"""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from service import claude_login_code_service as code_service
from service.audit_service import AuditAction
from service.claude_login_account_repository import ClaudeLoginAccount
from service.claude_login_account_service import AccountCredential
from service.claude_login_mail_client import MagicLinkMail

START_TIME = datetime(2026, 10, 26, 0, 34, 0, tzinfo=timezone.utc)
MAIL_TIME = START_TIME + timedelta(seconds=20)
CLIENT = {'actor_ip': '1.2.3.4', 'client_ip': '1.2.3.4', 'proxy_chain': [], 'user_agent': 'UA'}
MAIL = MagicLinkMail('<m1@anthropic>', MAIL_TIME, 'https://claude.ai/magic-link#t')


def build_account(account_id, address, is_enabled=True):
    return ClaudeLoginAccount(account_id, address, f'계정{account_id}', b'x', 'pbkdf2-aes256gcm-v1',
                              is_enabled, None, False, START_TIME, START_TIME)


ACCOUNTS = {1: build_account(1, 'me@gmail.com'), 2: build_account(2, 'work@gmail.com'),
            3: build_account(3, 'off@gmail.com', is_enabled=False)}


@pytest.fixture(autouse=True)
def configured_service():
    code_service._reset_for_test()
    repository = code_service.account_repository
    with patch.object(code_service, '_now', return_value=START_TIME), \
            patch.object(code_service, '_sleep'), \
            patch.object(repository, 'list_accounts',
                         lambda is_enabled_only=False: [a for a in ACCOUNTS.values() if a.is_enabled or not is_enabled_only]), \
            patch.object(repository, 'find_account', lambda account_id: ACCOUNTS.get(account_id)), \
            patch.object(repository, 'mark_success') as mark_success, \
            patch.object(code_service.account_service, 'load_credential',
                         lambda account: AccountCredential(account.id, account.gmail_address,
                                                           account.display_name, 'app-password')):
        yield mark_success


def run_job(find_mail=None, read_code=None, account_id=1, trigger='auto'):
    """동기 실행 + audit_service.record 호출 목록 반환"""
    with patch.object(code_service, 'find_new_magic_link_mail', find_mail or (lambda *a, **k: MAIL)), \
            patch.object(code_service, 'read_login_code', read_code or (lambda *a, **k: '027696')), \
            patch.object(code_service.audit_service, 'record') as record:
        results = code_service.start_requests(trigger, CLIENT, account_id, run_in_thread=False)
    return results, record


def test_issued_audit_detail_has_account_and_excludes_code_and_password():
    _, record = run_job()
    assert record.call_count == 1
    assert record.call_args.args[1] == AuditAction.CLAUDE_CODE_ISSUED
    assert record.call_args.args[3]['account_id'] == 1
    assert '027696' not in repr(record.call_args)
    assert 'app-password' not in repr(record.call_args)


SENDER = 'service.claude_login_event_notifier.send_project_event'
