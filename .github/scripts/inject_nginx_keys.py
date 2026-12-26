#!/usr/bin/env python3
"""nginx.conf 의 자리표시자 치환: 키 > map 항목, 신뢰 프록시 > set_real_ip_from (배포 워크플로우 전용)

nginx map 의 문자열 항목은 대소문자를 구분하지 않으므로 키는 정규식 항목("~^...$")으로 넣음
키·주소 값은 출력하지 않음 (개수만)
"""
import ipaddress
import os
import re
import sys


def split_keys(value: str) -> list:
    """쉼표·줄바꿈 구분 > 앞뒤 공백·빈 항목 제거"""
    return [key.strip() for key in re.split(r'[,\n]', value or '') if key.strip()]


def to_map_entry(key: str) -> str:
    """대소문자를 구분하는 nginx map 항목 (정규식 이스케이프 > nginx 따옴표 문자열 이스케이프)"""
    pattern = '~^' + re.escape(key) + '$'
    return '"' + pattern.replace('\\', '\\\\').replace('"', '\\"') + '" 1;'


def to_trust_directive(address: str) -> str:
    """IP 또는 CIDR 1건 > set_real_ip_from (형식이 아니면 ValueError, 값은 문구에 넣지 않음)"""
    try:
        network = ipaddress.ip_network(address, strict=False)
    except ValueError:
        raise ValueError('TRUSTED_PROXY_LIST has an entry that is not an IP address or CIDR') from None
    if network.prefixlen == 0:
        raise ValueError('TRUSTED_PROXY_LIST must not trust every address')
    return f'set_real_ip_from {network};'


def inject(conf: str, ai_keys: list, admin_keys: list, trusted_proxies: list) -> str:
    if not ai_keys or not admin_keys:
        raise ValueError('OLLAMA_API_KEY_LIST and ADMIN_API_KEY_LIST secrets are both required')
    for placeholder, keys in (('{{OLLAMA_API_KEY_LIST}}', ai_keys), ('{{ADMIN_API_KEY_LIST}}', admin_keys)):
        if placeholder not in conf:
            raise ValueError(f'{placeholder} not found in nginx.conf')
        conf = conf.replace(placeholder, '\n        '.join(to_map_entry(key) for key in keys))
    if '{{TRUSTED_PROXY_LIST}}' not in conf:
        raise ValueError('{{TRUSTED_PROXY_LIST}} not found in nginx.conf')
    return conf.replace('{{TRUSTED_PROXY_LIST}}', '\n    '.join(map(to_trust_directive, trusted_proxies)))


def main(path: str) -> int:
    ai_keys = split_keys(os.environ.get('OLLAMA_API_KEY_LIST', ''))
    admin_keys = split_keys(os.environ.get('ADMIN_API_KEY_LIST', ''))
    trusted_proxies = split_keys(os.environ.get('TRUSTED_PROXY_LIST', ''))
    with open(path, encoding='utf-8', newline='') as source:
        conf = source.read()
    try:
        conf = inject(conf, ai_keys, admin_keys, trusted_proxies)
    except ValueError as error:
        print(f'::error::{error}')
        return 1
    # 소유자가 한 키로 AI 호출과 관리를 함께 쓰기로 함 (#308): 막지 않고 겹친 개수만 알림
    shared_count = len(set(ai_keys) & set(admin_keys))
    if shared_count:
        print(f'::warning::{shared_count} key(s) in ADMIN_API_KEY_LIST also open AI call routes: '
              'every caller holding that key has admin access')
    with open(path, 'w', encoding='utf-8', newline='') as target:
        target.write(conf)
    print(f'[SUCCESS] API keys injected (ai={len(ai_keys)}, admin={len(admin_keys)}, trusted proxies={len(trusted_proxies)})')
    if not trusted_proxies:
        print('::warning::AI_SERVER_TRUSTED_PROXY_LIST is empty: clients behind the reverse proxy share one rate limit')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
