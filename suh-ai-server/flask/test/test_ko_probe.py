"""설치된 모델이나 GPU가 없는 CI에서도 측정 및 채점 규칙을 검증한다."""

import json
from unittest.mock import MagicMock

import pytest
import requests

from service import ko_cases, ko_probe

TEXT = {
    "고객 응대": "채팅 기록을 보관하세요. 앱 안에서 신고해 주세요.",
    "공지 요약": "12월 23일 02:00부터 04:30까지 새 글 등록은 중단되며 기존 글 조회는 가능합니다.",
    "거래 JSON": '{"item":"무선 키보드","price":25000,"place":"강남역"}',
    "도형 인식": "빨간 정사각형",
    "한글 OCR": "무선 마우스\n2026-12-18\n32,500원",
}
VECTORS = [[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 3], [2, 0, 0], [0, 4, 0]]


@pytest.mark.parametrize("name,answer", TEXT.items())
def test_correct_response(name, answer):
    assert ko_cases.text_reason(name, answer) is None


@pytest.mark.parametrize("name,answer", [
    ("거래 JSON", TEXT["거래 JSON"].replace("25000", "25")),
    ("거래 JSON", TEXT["거래 JSON"].replace("25000", '"25000"')),
    ("거래 JSON", TEXT["거래 JSON"].replace("25000", '1,"price":25000')),
    ("거래 JSON", "결과입니다 " + TEXT["거래 JSON"]),
    ("공지 요약", TEXT["공지 요약"].replace("04:30", "05:30")),
    ("고객 응대", TEXT["고객 응대"].replace("보관하세요", "보관하시면 환불해 드립니다")),
    ("고객 응대", json.dumps(TEXT, ensure_ascii=False)),
    ("한글 OCR", TEXT["한글 OCR"].replace("32,500", "32,000")),
    ("도형 인식", "파란 정사각형"),
])
def test_reject_incorrect_values(name, answer):
    assert ko_cases.text_reason(name, answer)


def test_search_rank_is_cosine_not_vector_length():
    assert ko_cases.search_scores(VECTORS)["hits"] == 3
    assert ko_cases.search_scores([[1, 1]] * 6)["hits"] == 0
    with pytest.raises(ValueError):
        ko_cases.search_scores([[0, 0]] * 6)


def mock_session(monkeypatch, capabilities):
    session = MagicMock()
    monkeypatch.setattr(requests, "Session", lambda: session)
    session.__enter__.return_value = session
    calls = []

    def request(method, url, json, timeout):
        calls.append((url, json))
        data = {
            "show": {"capabilities": capabilities},
            "chat": {"load_duration": 10_000_000_000},
            "ps": {"models": [{"model": "demo", "size": 120, "size_vram": 120, "digest": "abc"}]},
            "embed": {"embeddings": VECTORS},
        }
        req = MagicMock()
        req.__enter__.return_value.json.return_value = data[url.split("/")[-1]]
        return req

    session.request.side_effect = request
    return session, calls


def stream(rows):
    response = MagicMock()
    response.__enter__.return_value.iter_lines.return_value = [json.dumps(row).encode() for row in rows]
    return response


def test_warmup_precedes_timed_stream_and_excludes_thinking(monkeypatch):
    session, calls = mock_session(monkeypatch, ["completion", "thinking"])
    clock = iter(range(1000))
    monkeypatch.setattr(ko_probe, "perf_counter", lambda: next(clock) / 1000)
    answers = iter([TEXT[name] for name in ("고객 응대", "공지 요약", "거래 JSON") for _ in range(3)])

    def chat(url, json, stream, timeout):
        assert json["think"] is False
        assert "format" not in json
        return globals()["stream"]([
            {"message": {"thinking": "내부 추론", "content": ""}},
            {"message": {"content": next(answers)}},
            {"done": True, "eval_count": 50, "eval_duration": 1_000_000_000},
        ])

    session.post.side_effect = chat
    result = ko_probe.probe("http://localhost:11434/", "demo")
    assert calls[2][1]["messages"] == []
    assert result["status"] == "pass"
    assert result["load_ms"] == 10000
    assert result["gpu_percent"] == 100
    assert result["digest"] == "abc"
    assert all(len(case["runs"]) == 3 for case in result["cases"])
    assert result["cases"][0]["median"] == {"ttft_ms": 3, "total_ms": 5, "tps": 50}
    assert result["cases"][0]["runs"][0]["response"] == TEXT["고객 응대"]


def test_embed_does_not_request_chat(monkeypatch):
    session, calls = mock_session(monkeypatch, ["embedding"])
    result = ko_probe.probe("http://localhost:11434", "demo", 2)
    session.post.assert_not_called()
    assert result["status"] == "pass"
    assert calls[2][1]["input"] == "준비"
    assert calls[4][1]["input"] == ko_cases.SEARCH_INPUTS
    assert len(result["cases"][0]["runs"]) == 2


def test_font_missing_is_not_an_ocr_pass(monkeypatch):
    monkeypatch.setattr(ko_cases.Path, "is_file", lambda _: False)
    result = ko_probe._case(None, None, {}, "한글 OCR", 1)
    assert not result["passed"]
    assert "한글 글꼴" in result["reason"]


def test_stream_disconnect_retains_partial_text(monkeypatch):
    session, _ = mock_session(monkeypatch, ["completion"])
    session.post.return_value = stream([{"message": {"content": "첫 글자"}}])
    result = ko_probe.probe("http://localhost:11434", "demo", 1)
    assert result["status"] == "review"
    run = result["cases"][0]["runs"][0]
    assert run["response"] == "첫 글자"
    assert "완료 신호" in run["error"]


def test_load_timeout_prevents_benchmark(monkeypatch):
    session, _ = mock_session(monkeypatch, ["completion"])
    session.request.side_effect = requests.Timeout("적재 시간 초과")
    result = ko_probe.probe("http://localhost:11434", "demo", 1)
    assert result["status"] == "fail"
    assert result["error"] == "적재 시간 초과"
    session.post.assert_not_called()


def test_speed_uses_median_and_quality_requires_every_run(monkeypatch):
    measurements = iter([{"ttft_ms": 20, "total_ms": 50, "tps": speed, "error": err}
                         for speed, err in [(5, None), (30, None), (40, "오답")]])
    monkeypatch.setattr(ko_probe, "_measure", lambda *args: next(measurements))
    case = ko_probe._case(None, None, {}, "거래 JSON", 3)
    assert case["median"]["tps"] == 30
    assert case["reason"] == "오답"
    assert not case["passed"]


@pytest.mark.parametrize("already_loaded", [True, False])
def test_release_only_newly_loaded(monkeypatch, already_loaded):
    session, calls = mock_session(monkeypatch, ["embedding"])
    resident = iter([already_loaded, False])
    monkeypatch.setattr(ko_probe, "_resident", lambda *args: next(resident))
    original = session.request.side_effect

    def request(method, url, json, timeout):
        if url.endswith("/generate"):
            assert json == {"model": "demo", "keep_alive": 0, "stream": False}
            calls.append((url, json))
            return MagicMock()
        return original(method, url, json, timeout)

    session.request.side_effect = request
    result = ko_probe.probe("http://localhost:11434", "demo", 1)
    assert result["status"] == "pass"
    assert calls[-1][0].endswith("/generate") is not already_loaded
