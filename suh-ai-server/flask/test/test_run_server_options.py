"""test_run_server_options.py — waitress 실행 옵션: 프록시 IP 헤더 유지 (#186), 내부 주소 접속 차단"""
import ast
import os
from unittest import mock

import pytest

from util import common_util

RUN_PATH = os.path.join(os.path.dirname(__file__), '..', 'run.py')


def find_serve_keywords() -> dict:
    """run.py 의 serve(...) 호출 > {옵션 이름: 값}"""
    tree = ast.parse(open(RUN_PATH, encoding='utf-8').read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'serve':
            return {keyword.arg: keyword.value for keyword in node.keywords}
    raise AssertionError('serve() call not found in run.py')


def test_serve_keeps_forwarded_headers_for_audit_ip():
    # waitress 3.x 기본값은 X-Forwarded-For 삭제 > 감사로그 IP 가 127.0.0.1 로만 남음
    keywords = find_serve_keywords()
    assert 'clear_untrusted_proxy_headers' in keywords
    assert isinstance(keywords['clear_untrusted_proxy_headers'], ast.Constant)
    assert keywords['clear_untrusted_proxy_headers'].value is False


def test_internal_image_url_is_never_requested():
    for url in ('http://127.0.0.1:5000/x', 'http://localhost/x', 'http://[::ffff:127.0.0.1]/x', 'http://10.0.0.1/x'):
        with mock.patch.object(common_util.requests.Session, 'get') as get, pytest.raises(ValueError):
            common_util.download_image_from_url(url)
        get.assert_not_called()


def test_image_url_redirect_to_internal_address_is_refused():
    redirect = mock.Mock(is_redirect=True, headers={'Location': 'http://127.0.0.1:5000/x'})
    with mock.patch.object(common_util.requests.Session, 'get', return_value=redirect) as get, pytest.raises(ValueError):
        common_util.download_image_from_url('http://93.184.215.14/a.png')
    assert get.call_count == 1
