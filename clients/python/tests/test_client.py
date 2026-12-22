"""클라이언트 동작 테스트: 로컬 127.0.0.1 http.server만 사용"""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import suh_control_tower
from suh_control_tower import ControlTowerClient, NotifyResult


class FakeServer:
    """응답 상태·본문·지연을 지정하고 받은 요청을 기록하는 테스트 서버"""

    def __init__(self, status=202, response_body=None, delay_seconds=0.0):
        self.received_requests = []
        outer = self
        self.status = status
        self.response_body = response_body if response_body is not None else {"accepted": True, "deduplicated": False}
        self.delay_seconds = delay_seconds

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length)
                outer.received_requests.append((self.path, dict(self.headers), raw))
                time.sleep(outer.delay_seconds)
                payload = outer.response_body
                data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                try:
                    self.send_response(outer.status)
                    for name, value in getattr(outer, "extra_headers", {}).items():
                        self.send_header(name, value)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = "http://127.0.0.1:%d" % self.httpd.server_port
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def make_server():
    servers = []

    def factory(**kwargs):
        server = FakeServer(**kwargs)
        servers.append(server)
        return server

    yield factory
    for server in servers:
        server.close()


def make_client(server, **kwargs):
    return ControlTowerClient(base_url=server.base_url, project="suh-ai", token="secret-token-123", **kwargs)


def test_redirect_not_followed_and_token_not_forwarded(make_server):
    target = make_server()
    redirector = make_server(status=302)
    redirector.extra_headers = {"Location": target.base_url + "/control/events"}
    result = make_client(redirector).notify("report", "제목")
    assert (result.is_accepted, result.status_code, result.error_code) == (False, 302, "http_302")
    assert target.received_requests == []


def test_repr_has_no_token(make_server):
    server = make_server()
    assert "secret-token-123" not in repr(make_client(server))
    assert "secret-token-123" not in str(make_client(server))
