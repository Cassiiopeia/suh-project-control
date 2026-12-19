"""한국어 서비스 적합성 자동 검사. 통과는 사람이 판단할 자연스러움을 보장하지 않는다."""

import base64
import hashlib
import json
import re
from statistics import median
from time import perf_counter

import requests

from .ko_cases import EXPECTED, PROMPTS, SEARCH_INPUTS, image_fixture, search_scores, text_reason

VERSION = "ko-1"
OPTIONS = {"num_ctx": 4096, "temperature": 0, "num_predict": 192, "seed": 42}
SEARCH = "한국어 검색"
VISION = ("한글 OCR", "도형 인식")


def _elapsed(start):
    return round((perf_counter() - start) * 1000, 2)


def _check(data):
    if data.get("error"):
        raise ValueError(data["error"])
    return data


def _json(session, url, body=None):
    method = "GET" if body is None else "POST"
    with session.request(method, url, json=body, timeout=(5, 180)) as response:
        response.raise_for_status()
        return _check(response.json())


def _stream(session, url, body, run):
    # 스트림을 읽을 때 버퍼가 찰 때까지 기다리면 첫 글자 도착 시간을 부풀리게 된다.
    start = perf_counter()
    with session.post(url, json=body, stream=True, timeout=(5, 45)) as response:
        response.raise_for_status()
        for line in response.iter_lines(chunk_size=1):
            if _elapsed(start) > 60_000:
                raise TimeoutError("스트리밍이 60초를 초과했습니다.")
            if not line.strip():
                continue
            row = _check(json.loads(line))
            run["response"] += row.get("message", {}).get("content", "")
            if run["ttft_ms"] is None:
                # 일부 GGUF 템플릿은 별도 thinking 필드 대신 본문에 추론 과정을 넣는다.
                visible = re.sub(r"<think>.*?(?:</think>|$)", "", run["response"], flags=re.S).strip()
                if visible and not "<think>".startswith(visible):
                    run["ttft_ms"] = _elapsed(start)
            if row.get("done"):
                run["total_ms"] = _elapsed(start)
                duration = row.get("eval_duration", 0)
                count = row.get("eval_count", 0)
                run["tokens"] = count
                run["load_ms"] = round(row.get("load_duration", 0) / 1e6, 2)
                if duration and count:
                    run["tps"] = round(count * 1e9 / duration, 2)
                if row.get("done_reason") == "length":
                    raise ValueError("토큰 한도에 도달했습니다.")
                if run["ttft_ms"] is None:
                    raise ValueError("표시할 응답이 없습니다.")
                return
        raise ValueError("스트림이 완료 신호 없이 종료되었습니다.")


def _measure(session, api, base, case, image):
    run = {"ttft_ms": None, "total_ms": None, "tps": None, "response": "", "error": None}
    start = perf_counter()
    try:
        if case["name"] == SEARCH:
            data = _json(session, api + "/embed", {**base, "input": SEARCH_INPUTS})
            run["total_ms"] = _elapsed(start)
            run["load_ms"] = round(data.get("load_duration", 0) / 1e6, 2)
            scores = search_scores(data["embeddings"])
            # 원 벡터 수만 개를 저장하는 대신 질의별 전체 유사도 및 정답 순서를 보존한다.
            run["response"] = json.dumps(scores, ensure_ascii=False)
            if scores["hits"] != 3:
                run["error"] = f"한국어 검색 1위 정답 {scores['hits']}/3"
        else:
            message = {"role": "user", "content": case["prompt"]}
            if image:
                message["images"] = [image]
            _stream(session, api + "/chat", {**base, "messages": [message], "stream": True}, run)
            run["error"] = text_reason(case["name"], run["response"])
    except Exception as exc:
        run["error"] = str(exc)[:500] or type(exc).__name__
        if run["total_ms"] is None:
            run["total_ms"] = _elapsed(start)
    return run


def _case(session, api, base, name, repeats):
    limits = {"total_ms": 2000} if name == SEARCH else {
        "ttft_ms": 5000 if name in VISION else 2000,
        "total_ms": 15000 if name in VISION else 8000,
        "tps": 20,
    }
    case = {"name": name, "passed": False, "runs": [], "reason": "", "limits": limits,
            "prompt": PROMPTS.get(name, SEARCH_INPUTS), "expected": EXPECTED[name], "median": {}}
    image = None
    if name in VISION:
        try:
            image, case["font"] = image_fixture(name)
            case["image_sha256"] = hashlib.sha256(base64.b64decode(image)).hexdigest()
        except (OSError, ValueError) as exc:
            case["reason"] = str(exc)
            return case
    runs = [_measure(session, api, base, case, image) for _ in range(repeats)]
    case["runs"] = runs
    failures = [r["error"] for r in runs if r["error"]]
    for metric, limit in limits.items():
        values = [run[metric] for run in runs if run[metric] is not None]
        if len(values) != repeats:
            failures.append(f"{metric} 측정 누락")
            continue
        value = case["median"][metric] = round(median(values), 2)
        if (value < limit if metric == "tps" else value > limit):
            failures.append(f"{metric} 중앙값 {value}, 기준 {limit} 미달")
    case["reason"] = " / ".join(dict.fromkeys(failures))
    case["passed"] = not failures
    return case


def _gpu(session, api, result):
    try:
        running = _json(session, api + "/ps")["models"]
        entry = next(row for row in running if result["model"] in (row.get("name"), row.get("model")))
        result["vram_bytes"] = entry["size_vram"]
        result["gpu_percent"] = round(100 * entry["size_vram"] / entry["size"], 2)
        result["digest"] = entry.get("digest")
    except (requests.RequestException, KeyError, ValueError, StopIteration, ZeroDivisionError, TypeError):
        result["gpu_warning"] = "메모리 적재 비율을 확인하지 못했습니다."


def _resident(session, api, model):
    # 식별할 수 없을 때는 보수적으로 상주 모델로 간주한다.
    try:
        return any(model in (row.get("model"), row.get("name"))
                   for row in _json(session, api + "/ps")["models"])
    except (requests.RequestException, KeyError, ValueError, TypeError):
        return True


def probe(base_url, model, repeats=3):
    """설치된 모델 1개를 적재한 뒤 기능별로 순차 검사한다. 운영 모델을 강제 언로드하지 않는다."""
    if type(repeats) is not int or not 1 <= repeats <= 5:
        raise ValueError("반복 수는 1~5 사이 정수여야 합니다.")
    result = {"model": model, "status": "fail", "load_ms": None, "gpu_percent": None,
              "cases": [], "error": None, "version": VERSION, "repeats": repeats, "options": OPTIONS.copy()}
    api = base_url.rstrip("/") + "/api"
    try:
        with requests.Session() as session:
            info = _json(session, api + "/show", {"model": model})
            caps = result["capabilities"] = info.get("capabilities", [])
            if info.get("remote_model") or info.get("remote_host"):
                raise ValueError("원격 모델은 로컬 하드웨어 평가에서 제외합니다.")
            base = {"model": model, "keep_alive": "5m", "options": OPTIONS}
            names = []
            if "completion" in caps:
                names.extend(name for name in PROMPTS if name not in VISION)
                if "vision" in caps:
                    names.extend(VISION)
                if "thinking" in caps:
                    base["think"] = False
                warm = {"messages": [], "stream": False}
                path = "/chat"
            elif "embedding" in caps:
                names.append(SEARCH)
                warm = {"input": "준비"}
                path = "/embed"
            else:
                raise ValueError("생성 또는 임베딩 기능이 확인되지 않습니다.")
            result["resident_before"] = _resident(session, api, model)
            start = perf_counter()
            data = _json(session, api + path, {**base, **warm})
            result["warmup_ms"] = _elapsed(start)
            result["load_ms"] = round(data["load_duration"] / 1e6, 2) if "load_duration" in data else result["warmup_ms"]
            _gpu(session, api, result)
            try:
                for name in names:
                    result["cases"].append(_case(session, api, base, name, repeats))
            finally:
                # 직전 모델이 다음 모델을 CPU로 밀어내지 않도록 측정 종료 후 해제한다.
                if not result["resident_before"] and result.get("digest"):
                    try:
                        _json(session, api + "/generate",
                              {"model": model, "keep_alive": 0, "stream": False})
                        result["released"] = not _resident(session, api, model)
                    except (requests.RequestException, ValueError):
                        result["released"] = False
                    if not result["released"]:
                        result["gpu_warning"] = "측정 후 메모리 해제를 확인하지 못했습니다."
            passed = all(case["passed"] for case in result["cases"])
            result["status"] = "pass" if passed and result["gpu_percent"] == 100 else "review"
            if not any(run["response"] for case in result["cases"] for run in case["runs"]):
                result.update(status="fail", error="모든 요청에서 유효한 응답을 받지 못했습니다.")
    except Exception as exc:
        result["error"] = str(exc)[:500] or type(exc).__name__
    return result
