"""단일 Waitress 프로세스에서 실행하는 한국어 서비스 평가와 이력."""
import hashlib
import json
import os
import platform
import re
import subprocess
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import requests

from service.ko_probe import probe

BASE = 'http://127.0.0.1:11434'
DEFAULT_DIR = Path(__file__).resolve().parents[2] / 'data' / 'ko-benchmark'


def environment():
    # 기준이 바뀐 실행끼리 같은 점수로 비교하지 않게 평가 코드까지 식별한다.
    files = sorted(Path(__file__).parent.glob('ko_*.py'))
    fingerprint = hashlib.sha256(b''.join(p.read_bytes() for p in files)).hexdigest()
    info = {'suite': fingerprint, 'os': platform.platform(), 'python': platform.python_version(),
            'ollama': requests.get(BASE + '/api/version', timeout=5).json()['version']}
    try:
        info['gpu'] = subprocess.check_output(
            ['nvidia-smi', '--query-gpu=name,memory.total,driver_version', '--format=csv,noheader'],
            timeout=5, text=True, errors='replace', stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.SubprocessError):
        info['gpu'] = '확인 불가'
    return info


def inventory():
    response = requests.get(BASE + '/api/tags', timeout=10)
    response.raise_for_status()
    return {m['name']: m['digest'] for m in response.json()['models']}


class Benchmark:
    def __init__(self, directory=None):
        self.root = Path(directory or os.environ.get('KO_BENCHMARK_DIR') or DEFAULT_DIR)
        self.lock = threading.RLock()
        self.active = None

    def _save(self, record):
        # 결과를 쓰다 종료되더라도 완료된 이전 모델까지는 읽을 수 있어야 한다.
        with self.lock:
            self.root.mkdir(parents=True, exist_ok=True)
            path = self.root / (record['id'] + '.json')
            temp = path.with_suffix('.tmp')
            temp.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False), encoding='utf-8')
            temp.replace(path)

    def get(self, key):
        if not re.fullmatch('[0-9a-f]{32}', key):
            raise FileNotFoundError
        with self.lock:
            record = json.loads((self.root / (key + '.json')).read_text(encoding='utf-8'))
            if record['status'] == 'running' and key != self.active:
                record.update(status='interrupted', error='서버 재시작으로 중단됨')
            return record

    def history(self):
        records = []
        for path in sorted(self.root.glob('*.json'), key=lambda p: p.stat().st_mtime_ns, reverse=True)[:50]:
            try:
                entry = self.get(path.stem)
                entry.pop('results')
                records.append(entry)
            except (FileNotFoundError, ValueError, KeyError):
                continue
        return records

    def start(self, data):
        if not isinstance(data, dict):
            raise ValueError('JSON 객체가 필요합니다.')
        count = data.get('repeats', 3)
        if type(count) is not int or not 1 <= count <= 5:
            raise ValueError('반복 횟수는 1~5 사이의 정수입니다.')
        tags = inventory()
        names = data.get('models', list(tags))
        if not isinstance(names, list) or not names or any(
                not isinstance(n, str) or n not in tags for n in names):
            raise ValueError('설치된 모델을 하나 이상 선택하세요.')
        key = uuid.uuid4().hex
        record = dict(id=key, models=list(dict.fromkeys(names)), repeats=count, completed=0,
                      status='running', created_at=datetime.now(timezone.utc).isoformat(),
                      results=[], environment={}, error=None)
        with self.lock:
            if self.active:
                raise RuntimeError('이미 평가가 진행 중입니다.')
            self.active = key
            try:
                self._save(record)
                threading.Thread(target=self._run, args=(record, tags), daemon=True).start()
            except Exception:
                self.active = None
                raise
        return key

    def _run(self, record, tags):
        try:
            record['environment'] = environment()
            for name in record['models']:
                try:
                    if inventory().get(name) != tags[name]:
                        raise ValueError('대기 중 모델 버전이 변경되었거나 삭제되었습니다.')
                    result = probe(BASE, name, record['repeats'])
                    if inventory().get(name) != tags[name]:
                        raise ValueError('측정 중 모델이 변경되어 결과를 무효화했습니다.')
                except Exception as exc:
                    result = dict(model=name, status='fail', cases=[], error=str(exc))
                result['digest'] = tags[name]
                record['results'].append(result)
                record['completed'] += 1
                self._save(record)
            record['status'] = 'done'
        except Exception as exc:
            record.update(status='failed', error=str(exc))
        finally:
            record['finished_at'] = datetime.now(timezone.utc).isoformat()
            with self.lock:
                self.active = None
                self._save(record)
