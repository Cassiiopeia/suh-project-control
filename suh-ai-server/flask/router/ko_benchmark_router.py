"""고정된 한국어 평가만 허용해 관리 API가 임의 프롬프트를 저장하지 않게 한다."""
import requests
from flask import Blueprint, request, jsonify

from service.audit_service import AuditCategory, AuditAction
from service.ko_benchmark import Benchmark
from util.audit_helper import audited, set_audit_detail

ko_bp = Blueprint('ko_benchmark', __name__, url_prefix='/models/benchmark')
benchmark = Benchmark()


@ko_bp.get('')
def history():
    return jsonify(runs=benchmark.history())


@ko_bp.get('/<key>')
def details(key):
    try:
        return jsonify(benchmark.get(key))
    except FileNotFoundError:
        return jsonify(error='평가 기록이 없습니다.'), 404


@ko_bp.post('')
@audited(AuditCategory.MODEL, AuditAction.MODEL_BENCHMARK)
def start():
    try:
        key = benchmark.start(request.get_json(silent=True))
        set_audit_detail({'run_id': key})
        return jsonify(id=key), 202
    except requests.RequestException:
        return jsonify(error='Ollama 설치 목록을 확인할 수 없습니다.'), 503
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except RuntimeError as exc:
        return jsonify(error=str(exc)), 409
