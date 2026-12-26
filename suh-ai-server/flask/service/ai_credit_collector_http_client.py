"""
저장된 세션 > 브라우저 없이 HTTP 로 남은 크레딧 읽기 (#351): 지금은 Claude Console 만
막히면(로그인 확인, 봇 확인, 형식 변경) HttpReadUnavailableError > 호출한 쪽이 브라우저로 다시 읽음
세션 키·쿠키는 로그에 남기지 않고, 리디렉션을 따라가지 않아 쿠키가 다른 주소로 나가지 않음
"""
import copy
import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from http.cookiejar import http2time
from urllib.parse import urlsplit

from config import ai_credit_collector_config as config
from service.ai_credit_collector_browser_client import (
    ANTHROPIC_ORGANIZATIONS_PATH, ANTHROPIC_PREPAID_CREDITS_PATH, CollectorBrowserError,
    select_anthropic_prepaid_organizations, to_anthropic_balance)

logger = logging.getLogger(__name__)

ANTHROPIC_HOST = 'platform.claude.com'


class HttpReadUnavailableError(Exception):
    """HTTP 만으로는 읽지 못함 (이유는 메시지, 값 없음)"""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """리디렉션은 따라가지 않고 실패로 (로그인 화면 이동)"""

    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def read_anthropic_balances(storage_state: dict):
    """조직 목록 > 선불 조직별 크레딧 > (잔액 목록, 서버가 바꾼 쿠키를 반영한 세션)"""
    session = copy.deepcopy(storage_state)
    organizations = _get_json(session, ANTHROPIC_HOST, ANTHROPIC_ORGANIZATIONS_PATH)
    if not isinstance(organizations, list):
        raise HttpReadUnavailableError('organizations format')
    try:
        balances = [to_anthropic_balance(organization, _get_json(
                        session, ANTHROPIC_HOST,
                        ANTHROPIC_PREPAID_CREDITS_PATH.format(organization_id=organization['uuid'])))
                    for organization in select_anthropic_prepaid_organizations(organizations)]
    except (CollectorBrowserError, KeyError) as error:
        raise HttpReadUnavailableError('credits format') from error
    return balances, session


def build_cookie_header(storage_state: dict, host: str, now: float) -> str:
    """이 주소에 보낼 쿠키만 (도메인 일치, 만료 전)"""
    return '; '.join(f"{cookie['name']}={cookie['value']}" for cookie in storage_state.get('cookies', [])
                     if _is_cookie_for_host(cookie, host) and not 0 < cookie.get('expires', -1) < now)


def apply_set_cookies(storage_state: dict, host: str, set_cookie_headers: list, now: float):
    """서버가 새로 준 값·만료로 기존 쿠키 갱신 (새 쿠키는 만들지 않음, 삭제용 지난 만료는 덮지 않음)"""
    for header in set_cookie_headers:
        name, value, expires = _parse_set_cookie(header, now)
        if not value or 0 <= expires <= now:
            continue
        for cookie in storage_state.get('cookies', []):
            if cookie['name'] == name and _is_cookie_for_host(cookie, host):
                cookie['value'] = value
                cookie['expires'] = expires


def _parse_set_cookie(header: str, now: float):
    """Set-Cookie 한 줄 > (이름, 값, 만료 시각 초. 만료가 없으면 -1), Max-Age 가 Expires 보다 우선"""
    pair, *attribute_texts = header.split(';')
    name, _, value = pair.partition('=')
    attributes = {key.strip().lower(): text.strip()
                  for key, _, text in (attribute.partition('=') for attribute in attribute_texts)}
    max_age = attributes.get('max-age', '')
    if max_age.lstrip('-').isdigit():
        expires = max(now + int(max_age), 0)
    else:
        parsed_time = http2time(attributes.get('expires', ''))
        expires = -1 if parsed_time is None else parsed_time
    return name.strip(), value.strip(), expires


def _is_cookie_for_host(cookie: dict, host: str) -> bool:
    """'.claude.com' 은 하위 주소 포함, 점이 없으면 그 주소만"""
    domain = str(cookie.get('domain', ''))
    if domain.startswith('.'):
        return host == domain[1:] or host.endswith(domain)
    return host == domain


def _get_json(storage_state: dict, host: str, path: str):
    address = f'https://{host}{path}'
    request = urllib.request.Request(address, headers={
        'Cookie': build_cookie_header(storage_state, urlsplit(address).hostname, time.time()),
        'User-Agent': config.HTTP_USER_AGENT, 'Accept': 'application/json'})
    opener = urllib.request.build_opener(_NoRedirectHandler)
    try:
        with opener.open(request, timeout=config.HTTP_TIMEOUT_SECONDS) as response:
            apply_set_cookies(storage_state, host, response.headers.get_all('Set-Cookie') or [], time.time())
            return json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as error:
        raise HttpReadUnavailableError(f'status {error.code}') from error
    except (OSError, ValueError, http.client.HTTPException) as error:  # 응답이 중간에 끊긴 경우 포함
        raise HttpReadUnavailableError(type(error).__name__) from error


# 장부 제공자 코드 > HTTP 읽기 함수 (없는 제공자는 브라우저)
HTTP_BALANCE_READERS = {
    'anthropic': read_anthropic_balances,
}
