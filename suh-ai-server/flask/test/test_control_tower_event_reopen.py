"""#362: 발생형 알림을 해결 뒤 다시 열면, 새 발생 전까지는 자동 해결로 되돌아가면 안 된다"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from service.control_tower.store import ControlTowerStore

PROJECT_ID = "elum"
KIND = "alert"
TITLE = "elum 서버 오류"
BASE_TIME = datetime(2026, 12, 31, 0, 0, tzinfo=timezone.utc)
QUIET_PERIOD = timedelta(minutes=91)  # AUTO_RESOLVE_QUIET_PERIOD(90분)보다 길게


@pytest.fixture
def store(tmp_path):
    control_tower_store = ControlTowerStore(str(tmp_path / "control_tower.db"))
    control_tower_store.initialize()
    yield control_tower_store
    control_tower_store.close()


def _event_id(store, now):
    return store.recent_events(10, now=now)[0]["id"]


def test_다시_열면_새_발생_전까지는_자동_해결로_돌아가지_않는다(store):
    store.record_event(PROJECT_ID, KIND, "dedupe-1", BASE_TIME, title=TITLE)
    quiet_now = BASE_TIME + QUIET_PERIOD

    # 조용한 시간이 지나면 자동 해결 (정상 동작)
    auto_resolved = store.recent_events(10, now=quiet_now)[0]
    assert auto_resolved["is_resolved"] is True
    assert auto_resolved["is_auto_resolved"] is True

    event_id = _event_id(store, quiet_now)

    # 사람이 해결로 표시
    store.set_event_group_resolved(event_id, quiet_now, now=quiet_now)
    resolved = store.recent_events(10, now=quiet_now)[0]
    assert resolved["is_resolved"] is True

    # 사람이 다시 열기
    store.set_event_group_resolved(event_id, None, now=quiet_now)

    # 새 발생이 없는데도 바로 다음 조회에서 다시 자동 해결로 바뀌면 안 된다
    reopened = store.recent_events(10, now=quiet_now)[0]
    assert reopened["is_resolved"] is False, "다시 연 직후 바로 자동 해결로 돌아감 (#362)"
    assert reopened["is_auto_resolved"] is False

    # 다시 연 뒤로도 시간이 더 지나기만 하면(새 발생 없음) 계속 미해결로 남아야 한다
    still_open = store.recent_events(10, now=quiet_now + timedelta(hours=5))[0]
    assert still_open["is_resolved"] is False


def test_다시_연_뒤_새_발생이_오면_그_뒤로는_다시_조용한_시간_기준으로_자동_해결된다(store):
    store.record_event(PROJECT_ID, KIND, "dedupe-2", BASE_TIME, title=TITLE)
    quiet_now = BASE_TIME + QUIET_PERIOD
    event_id = _event_id(store, quiet_now)
    store.set_event_group_resolved(event_id, quiet_now, now=quiet_now)
    store.set_event_group_resolved(event_id, None, now=quiet_now)

    # 다시 연 뒤 실제로 새 발생이 들어옴 (dedupe 창 밖이라 새 행으로 들어감)
    new_occurrence_at = quiet_now + timedelta(hours=1)
    store.record_event(PROJECT_ID, KIND, "dedupe-2", new_occurrence_at, title=TITLE)

    just_after = store.recent_events(10, now=new_occurrence_at + timedelta(minutes=1))[0]
    assert just_after["is_resolved"] is False

    # 새 발생 기준으로 다시 90분 넘게 조용하면, 그제서야 자동 해결된다
    quiet_again = new_occurrence_at + QUIET_PERIOD
    auto_resolved_again = store.recent_events(10, now=quiet_again)[0]
    assert auto_resolved_again["is_resolved"] is True
    assert auto_resolved_again["is_auto_resolved"] is True


def test_사람이_손대지_않은_평범한_자동_해결은_그대로_동작한다(store):
    """기존 동작 보호: 아무도 다시 열지 않은 이벤트는 조용해지면 그대로 자동 해결된다"""
    store.record_event(PROJECT_ID, KIND, "dedupe-3", BASE_TIME, title=TITLE)
    quiet_now = BASE_TIME + QUIET_PERIOD
    group = store.recent_events(10, now=quiet_now)[0]
    assert group["is_resolved"] is True
    assert group["is_auto_resolved"] is True
