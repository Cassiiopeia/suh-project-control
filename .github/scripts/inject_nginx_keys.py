#!/usr/bin/env python3
"""nginx.conf 의 키 자리표시자를 map 항목으로 치환 (배포 워크플로우 전용)

nginx map 의 문자열 항목은 대소문자를 구분하지 않으므로 키는 정규식 항목("~^...$")으로 넣음
키 값은 출력하지 않음 (개수만)
"""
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


def inject(conf: str, ai_keys: list, admin_keys: list) -> str:
    if not ai_keys or not admin_keys:
        raise ValueError('OLLAMA_API_KEY_LIST and ADMIN_API_KEY_LIST secrets are both required')
    if set(ai_keys) & set(admin_keys):
        raise ValueError('ADMIN_API_KEY_LIST must not reuse a key from OLLAMA_API_KEY_LIST')
    for placeholder, keys in (('{{OLLAMA_API_KEY_LIST}}', ai_keys), ('{{ADMIN_API_KEY_LIST}}', admin_keys)):
        if placeholder not in conf:
            raise ValueError(f'{placeholder} not found in nginx.conf')
        conf = conf.replace(placeholder, '\n        '.join(to_map_entry(key) for key in keys))
    return conf


def main(path: str) -> int:
    ai_keys = split_keys(os.environ.get('OLLAMA_API_KEY_LIST', ''))
    admin_keys = split_keys(os.environ.get('ADMIN_API_KEY_LIST', ''))
    with open(path, encoding='utf-8', newline='') as source:
        conf = source.read()
    try:
        conf = inject(conf, ai_keys, admin_keys)
    except ValueError as error:
        print(f'::error::{error}')
        return 1
    with open(path, 'w', encoding='utf-8', newline='') as target:
        target.write(conf)
    print(f'[SUCCESS] API keys injected (ai={len(ai_keys)}, admin={len(admin_keys)})')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
