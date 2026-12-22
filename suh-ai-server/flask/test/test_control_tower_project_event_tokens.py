"""관제소 프로젝트 이벤트 토큰: 환경변수 경로 유지, 발급(해시만 저장), DB 관리 전환, 교체 유예, 폐기, 비밀값 없음, 두 입구·소스 목록 연결"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from control_tower_admin_fixtures import REGISTRY, dispatcher, make_app, store  # noqa: F401 (pytest 픽스처 재노출)
from control_tower_app_attention_api_fixtures import (  # noqa: F401
    BASE_TIME, attention_client, ingest, save_source, snapshot_document,
)
from service.control_tower import project_event_tokens
from service.control_tower import runtime as runtime_module
from service.control_tower.runtime import ControlTowerRuntime
from service.control_tower.project_event_tokens import (
    describe_project_token, is_project_token_configured, is_project_token_valid,
    issue_project_token, revoke_project_tokens,
)

NOW = datetime(2026, 11, 13, 3, 0, tzinfo=timezone.utc)
ENV_TOKEN = "abc"
SECRET_ENVIRON = {"CONTROL_TOWER_SECRET": "tower-secret", "CONTROL_EVENT_TOKEN_ELUM": ENV_TOKEN}
NO_SECRET_ENVIRON = {"CONTROL_EVENT_TOKEN_ELUM": ENV_TOKEN}


@pytest.fixture(autouse=True)
def reset_secret_missing_warning(monkeypatch):
    # 경고 간격 상태는 프로세스 전역이라 테스트마다 초기화
    monkeypatch.setattr(project_event_tokens, "_last_secret_missing_warning_monotonic", None)


def _all_stored_text(store) -> str:
    """DB 전체 테이블의 모든 행을 문자열로 (원문 저장 여부 검사용)"""
    connection = store._connection()
    table_names = [row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    rows = [tuple(row) for name in table_names for row in connection.execute(f'SELECT * FROM "{name}"')]
    return repr(rows)


def test_issue_returns_token_and_stores_only_hash(store):
    token = issue_project_token(store, "elum", NOW, SECRET_ENVIRON)

    assert len(token) >= 43
    assert token not in _all_stored_text(store)
    assert is_project_token_valid(store, "elum", token, NOW, SECRET_ENVIRON)
    assert is_project_token_configured(store, "elum", SECRET_ENVIRON)


def test_revoke_rejects_everything_and_stays_db_managed(store):
    issue_project_token(store, "elum", NOW, SECRET_ENVIRON)
    token_b = issue_project_token(store, "elum", NOW, SECRET_ENVIRON)

    assert revoke_project_tokens(store, "elum") is True
    assert not is_project_token_valid(store, "elum", token_b, NOW, SECRET_ENVIRON)
    assert not is_project_token_valid(store, "elum", ENV_TOKEN, NOW, SECRET_ENVIRON)
    assert not is_project_token_configured(store, "elum", SECRET_ENVIRON)
    assert describe_project_token(store, "elum", NOW, SECRET_ENVIRON) == {
        "is_db_managed": True, "has_current": False, "current_created_at": None,
        "has_previous": False, "previous_count": 0, "previous_expires_at": None, "is_env_configured": True,
    }
    assert revoke_project_tokens(store, "elum") is False


# ---- 두 입구·소스 목록 연결 (실제 os.environ 경로) ----

class _AcceptingDispatcher:
    """이벤트 접수만 흉내 (202)"""

    def accept_event(self, project_id, payload, now):
        return 202, {"accepted": True, "deduplicated": False}


@pytest.fixture
def event_client(store):
    runtime_module.set_runtime(ControlTowerRuntime(lambda: REGISTRY, store, _AcceptingDispatcher()))
    yield make_app().test_client()
    runtime_module.set_runtime(None)


@pytest.fixture
def real_environment(monkeypatch):
    for name, value in SECRET_ENVIRON.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("CONTROL_EVENT_TOKEN_ELUM_PREVIOUS", raising=False)
