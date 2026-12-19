"""운영 모델 없이도 실행 충돌, 버전 고정, 장애 복구를 검증한다."""
from threading import Event

import pytest

from service import ko_benchmark as module


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'inventory', lambda: {'a': 'hash-a', 'b': 'hash-b'})
    monkeypatch.setattr(module, 'environment', lambda: {'gpu': 'test'})
    return module.Benchmark(tmp_path)


@pytest.mark.parametrize('data', [None, [], {'models': []}, {'models': ['unknown']},
                                  {'models': [None]}, {'repeats': True}, {'repeats': 0}, {'repeats': 6}])
def test_reject(runner, data):
    with pytest.raises(ValueError):
        runner.start(data)


def test_single_run_and_restart(runner, monkeypatch):
    release = Event()
    entered = Event()

    def probe(base, name, count):
        entered.set()
        assert release.wait(3)
        if name == 'a':
            raise ValueError('적재 실패')
        return {'model': name, 'status': 'pass', 'cases': []}

    monkeypatch.setattr(module, 'probe', probe)
    key = runner.start({'models': ['a', 'b', 'b']})
    assert entered.wait(2)
    try:
        with pytest.raises(RuntimeError):
            runner.start({})
        assert runner.get(key)['status'] == 'running'
        assert module.Benchmark(runner.root).get(key)['status'] == 'interrupted'
    finally:
        release.set()
    for _ in range(100):
        if not runner.active:
            break
        Event().wait(.02)
    assert runner.history()[0]['status'] == 'done'
    assert 'results' not in runner.history()[0]
    a, b = runner.get(key)['results']
    assert a['error'] == '적재 실패'
    assert b['digest'] == 'hash-b'


def test_version_change(runner, monkeypatch):
    tags = iter([{'a': '1'}, {'a': '2'}])
    monkeypatch.setattr(module, 'inventory', lambda: next(tags))
    monkeypatch.setattr(module.threading.Thread, 'start', lambda thread: thread.run())
    key = runner.start({})
    assert '버전' in runner.get(key)['results'][0]['error']
    with pytest.raises(FileNotFoundError):
        runner.get('../private')
