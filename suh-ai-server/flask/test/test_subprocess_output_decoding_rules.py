"""하위 프로세스 출력 디코딩 규칙 (#247): 글자로 읽는 subprocess 호출은 errors 를 명시한다
Windows(한국어)에서 기본 인코딩은 cp949 라, 다른 인코딩(UTF-8·UTF-16 등) 바이트가 섞이면
subprocess 의 출력 읽기 스레드가 UnicodeDecodeError 로 죽고 nssm-stderr.log 에 Traceback 이 남는다: 소스 검사"""
import ast
from pathlib import Path


FLASK_ROOT = Path(__file__).resolve().parent.parent
# 관리 서버가 직접 띄우는 하위 프로세스가 있는 곳 (vendor·test 제외)
SOURCE_PATHS = sorted(list((FLASK_ROOT / 'service').rglob('*.py')) + list((FLASK_ROOT / 'util').rglob('*.py'))
                      + [FLASK_ROOT / 'app.py', FLASK_ROOT / 'run.py'])
SUBPROCESS_FUNCTION_NAMES = {'run', 'Popen', 'check_output', 'check_call', 'call'}
TEXT_MODE_KEYWORDS = ('text', 'universal_newlines', 'encoding')


def is_text_mode(call: ast.Call) -> bool:
    for keyword in call.keywords:
        if keyword.arg not in TEXT_MODE_KEYWORDS:
            continue
        if isinstance(keyword.value, ast.Constant) and keyword.value.value in (False, None):
            continue
        return True
    return False


def find_text_mode_calls_without_errors(path: Path) -> list:
    tree = ast.parse(path.read_text(encoding='utf-8'))
    missing = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == 'subprocess'
                and node.func.attr in SUBPROCESS_FUNCTION_NAMES):
            continue
        if is_text_mode(node) and not any(keyword.arg == 'errors' for keyword in node.keywords):
            missing.append(f'{path.relative_to(FLASK_ROOT)}:{node.lineno}')
    return missing


def test_글자로_읽는_하위_프로세스_호출은_errors_를_명시한다():
    missing = [location for path in SOURCE_PATHS for location in find_text_mode_calls_without_errors(path)]
    assert missing == []


def test_docker_출력은_UTF_8_로_읽는다():
    """docker CLI 는 콘솔 코드 페이지와 상관없이 UTF-8 로 쓴다 (cp949 로 읽으면 한글 로그가 깨지거나 실패)"""
    tree = ast.parse((FLASK_ROOT / 'service' / 'tts_service.py').read_text(encoding='utf-8'))
    docker_calls = [node for node in ast.walk(tree)
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == 'subprocess']
    assert docker_calls
    for call in docker_calls:
        encodings = [keyword.value.value for keyword in call.keywords
                     if keyword.arg == 'encoding' and isinstance(keyword.value, ast.Constant)]
        assert encodings == ['utf-8'], f'tts_service.py:{call.lineno}'
