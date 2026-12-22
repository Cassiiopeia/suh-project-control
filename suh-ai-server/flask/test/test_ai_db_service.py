"""AI 서버 DB 규칙: 이름 검증, 보호 대상 차단, 삭제 확인, 비번 1회 반환, 연결 문자열, 미설정, 클라이언트 SQL 조립, gbrain"""
from __future__ import annotations

import logging
from urllib.parse import unquote, urlsplit

import pytest

from ai_db_fixtures import PUBLIC_HOST, PUBLIC_PORT, FakePgAdminClient, make_service
from service.ai_db.ai_db_errors import (
    ConfirmMismatch, ProtectedObject,
)


@pytest.fixture
def client():
    return FakePgAdminClient()


@pytest.fixture
def service(client):
    return make_service(client)


# ---- 이름 검증·보호 대상 ----


@pytest.mark.parametrize("name", ["gbrain", "postgres", "template0", "template1", "pg_x"])
def test_보호_DB는_만들기_삭제_권한_모두_차단(service, client, name):
    with pytest.raises(ProtectedObject):
        service.create_database(name)
    with pytest.raises(ProtectedObject):
        service.delete_database(name, name)
    with pytest.raises(ProtectedObject):
        service.grant(name, "elum_member")
    assert client.calls == []


# ---- 삭제 확인 ----

def test_삭제는_확인_이름이_같아야_실행(service, client):
    with pytest.raises(ConfirmMismatch):
        service.delete_database("gbrain_elum", "gbrain_elu")
    with pytest.raises(ConfirmMismatch):
        service.delete_role("elum_member", None)
    assert client.calls == []

    service.delete_database("gbrain_elum", "gbrain_elum")
    assert "gbrain_elum" not in client.databases


# ---- 비번·연결 문자열 ----

def test_계정_만들기는_무작위_비번과_연결_문자열을_돌려주고_로그에_비번이_없다(service, client, caplog):
    caplog.set_level(logging.DEBUG)

    secret = service.create_role("team_a", "gbrain_elum")

    assert len(secret["password"]) >= 40
    assert client.roles["team_a"] == secret["password"]
    assert ("grant", "gbrain_elum", "team_a") in client.calls
    parsed = urlsplit(secret["connection_url"])
    assert (parsed.username, unquote(parsed.password), parsed.hostname, parsed.port, parsed.path) == \
        ("team_a", secret["password"], PUBLIC_HOST, PUBLIC_PORT, "/gbrain_elum")
    assert secret["display_url"] == f"postgresql://team_a@{PUBLIC_HOST}:{PUBLIC_PORT}/gbrain_elum"
    assert secret["password"] not in caplog.text


# ---- 미설정 ----


# ---- 클라이언트 SQL 조립 ----


# ---- gbrain 팀 브레인 ----


# ---- 설정 ----
