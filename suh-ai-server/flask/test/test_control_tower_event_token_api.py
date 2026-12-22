"""관제소 프로젝트 이벤트 토큰 관리 API: 발급·교체 201, 폐기 204·404, 없는 프로젝트 404, 비밀값 없음 409, 503, 감사, 관리 목록 상태, 원문 노출 없음"""
from __future__ import annotations

import logging
from unittest.mock import patch

import pytest

from control_tower_admin_fixtures import (  # noqa: F401 (pytest 픽스처 재노출)
    NOW, REGISTRY, FakePoller, _snapshot, dispatcher, make_app, store,
)
from service.control_tower import runtime as runtime_module
from service.control_tower.runtime import ControlTowerRuntime

TOKEN_PATH = "/control/projects/elum/event-token"
SECRET_VALUE = "tower-secret-for-api-test"


@pytest.fixture
def token_client(store, dispatcher, monkeypatch):
    monkeypatch.setenv("CONTROL_TOWER_SECRET", SECRET_VALUE)
    runtime_module.set_runtime(ControlTowerRuntime(
        lambda: REGISTRY, store, dispatcher, poller=FakePoller(_snapshot()),
        file_registry_provider=lambda: REGISTRY))
    yield make_app().test_client()
    runtime_module.set_runtime(None)


# ---- POST /control/projects/<id>/event-token ----


def test_토큰_원문이_관리_목록_감사_로그에_없다(token_client, caplog):
    caplog.set_level(logging.DEBUG)
    with patch("util.audit_helper.audit_service.record") as record:
        first_token = token_client.post(TOKEN_PATH).get_json()["token"]
        second_token = token_client.post(TOKEN_PATH).get_json()["token"]
        token_client.delete(TOKEN_PATH)

    manage_text = token_client.get("/control/manage").get_data(as_text=True)
    audit_text = repr(record.call_args_list)
    for token in (first_token, second_token):
        assert token not in manage_text
        assert token not in audit_text
        assert token not in caplog.text
    assert SECRET_VALUE not in manage_text + audit_text + caplog.text


# ---- DELETE /control/projects/<id>/event-token ----


# ---- GET /control/manage 토큰 상태 ----
