"""관제소 저장소: 여러 스레드의 장애 열기·이벤트 기록, close 후 재사용, 다른 스레드 사용, 이벤트 다시 열기(#362)"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest

from service.control_tower.check_runner import CheckResult
from service.control_tower.state_machine import Observation
from service.control_tower.store import ControlTowerStore

SERVICE_ID = "elum-api"
BASE_TIME = datetime(2026, 11, 6, 0, 0, tzinfo=timezone.utc)  # KST 09:00
OK = Observation(CheckResult(True, False, 200, 120, None, BASE_TIME), None, False)


@pytest.fixture
def store(tmp_path):
    control_tower_store = ControlTowerStore(str(tmp_path / "control_tower.db"))
    control_tower_store.initialize()
    yield control_tower_store
    control_tower_store.close()


def test_여러_스레드의_동시_장애_열기는_하나만_만든다(store):
    opened_ids: list[int] = []
    errors: list[Exception] = []

    def open_in_thread():
        try:
            opened_ids.append(store.open_incident(SERVICE_ID, "service_down", BASE_TIME))
        except Exception as error:  # noqa: BLE001 테스트에서 스레드 예외 수집
            errors.append(error)

    threads = [threading.Thread(target=open_in_thread) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(set(opened_ids)) == 1


def test_여러_스레드의_동시_이벤트_기록은_하나만_True다(store):
    results: list[bool] = []

    def record_in_thread():
        results.append(store.record_event("elum", "error", "same-key", BASE_TIME))

    threads = [threading.Thread(target=record_in_thread) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results.count(True) == 1


def test_이벤트를_다시_열면_새_발생_전까지는_자동_해결로_돌아가지_않는다(store):
    """#362: 90분 넘게 조용해 자동 해결됐다가, 사람이 해결 > 다시 열기를 누르면 새 발생 전까지는 미해결로 남아야 함"""
    quiet_now = BASE_TIME + timedelta(minutes=91)  # AUTO_RESOLVE_QUIET_PERIOD(90분)보다 길게
    store.record_event("elum", "alert", "reopen-key", BASE_TIME, title="elum 서버 오류")

    auto_resolved = store.recent_events(10, now=quiet_now)[0]
    assert auto_resolved["is_auto_resolved"] is True  # 조용하면 자동 해결 (정상)

    event_id = auto_resolved["id"]
    store.set_event_group_resolved(event_id, quiet_now, now=quiet_now)  # 사람이 해결로 표시
    store.set_event_group_resolved(event_id, None, now=quiet_now)  # 사람이 다시 열기

    reopened = store.recent_events(10, now=quiet_now)[0]
    assert reopened["is_resolved"] is False, "다시 연 직후 바로 자동 해결로 돌아감 (#362)"
