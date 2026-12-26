"""
관리 행위 감사로그 (PostgreSQL)
fail-open: DB 다운/URL 미설정이 관리 행위를 절대 막지 않는다.
category/action은 코드 enum + DB VARCHAR — 새 값 추가 시 마이그레이션 불필요.
"""
import logging
from enum import Enum
from urllib.parse import urlsplit

import psycopg2
from psycopg2.extras import Json

from config.db_config import get_audit_database_url

logger = logging.getLogger(__name__)

MAX_LIST_LINES = 500


class AuditCategory(str, Enum):
    PALWORLD = "PALWORLD"
    TTS = "TTS"
    MODEL = "MODEL"
    SYSTEM = "SYSTEM"  # 향후 확장용
    SUNSHINE = "SUNSHINE"
    CLAUDE_LOGIN = "CLAUDE_LOGIN"
    CONTROL_TOWER = "CONTROL_TOWER"
    AI_DB = "AI_DB"
    GBRAIN = "GBRAIN"
    AI_CREDIT = "AI_CREDIT"
    SSH_KEY = "SSH_KEY"
    WAKE_ON_LAN = "WAKE_ON_LAN"


class AuditAction(str, Enum):
    SERVER_START = "SERVER_START"
    SERVER_STOP = "SERVER_STOP"
    SERVER_RESTART = "SERVER_RESTART"
    SETTINGS_UPDATE = "SETTINGS_UPDATE"
    BACKUP_CREATE = "BACKUP_CREATE"
    SERVER_UPDATE = "SERVER_UPDATE"
    TTS_INSTALL = "TTS_INSTALL"
    TTS_START = "TTS_START"
    TTS_STOP = "TTS_STOP"
    TTS_VOICE_ADD = "TTS_VOICE_ADD"
    TTS_VOICE_DELETE = "TTS_VOICE_DELETE"
    MODEL_DELETE = "MODEL_DELETE"
    MODEL_BENCHMARK = "MODEL_BENCHMARK"
    MODEL_DOWNLOAD = "MODEL_DOWNLOAD"
    MODEL_DOWNLOAD_CANCEL = "MODEL_DOWNLOAD_CANCEL"
    BENCHMARK_CREATE = "BENCHMARK_CREATE"
    BENCHMARK_RESULT = "BENCHMARK_RESULT"
    SERVER_UPDATE_CHECK = "SERVER_UPDATE_CHECK"
    OLLAMA_START = "OLLAMA_START"
    OLLAMA_STOP = "OLLAMA_STOP"
    OLLAMA_RESTART = "OLLAMA_RESTART"
    OLLAMA_UNLOAD = "OLLAMA_UNLOAD"
    # Wake on LAN: 컴퓨터 등록·수정·삭제, 켜기
    WAKE_COMPUTER_CREATE = "WAKE_COMPUTER_CREATE"
    WAKE_COMPUTER_UPDATE = "WAKE_COMPUTER_UPDATE"
    WAKE_COMPUTER_DELETE = "WAKE_COMPUTER_DELETE"
    WAKE_COMPUTER_WAKE = "WAKE_COMPUTER_WAKE"
    SUNSHINE_START = "SUNSHINE_START"
    SUNSHINE_STOP = "SUNSHINE_STOP"
    SUNSHINE_RESTART = "SUNSHINE_RESTART"
    SUNSHINE_PAIR = "SUNSHINE_PAIR"
    SUNSHINE_UNPAIR = "SUNSHINE_UNPAIR"
    SUNSHINE_SESSION_CLOSE = "SUNSHINE_SESSION_CLOSE"
    # Claude 로그인 6자리 코드: 대기 시작 / 발급(성공·실패) / 클라이언트별 첫 열람
    CLAUDE_CODE_REQUEST = "CLAUDE_CODE_REQUEST"
    CLAUDE_CODE_ISSUED = "CLAUDE_CODE_ISSUED"
    CLAUDE_CODE_VIEW = "CLAUDE_CODE_VIEW"
    # Claude 로그인 Gmail 계정: 추가 / 수정(이름·사용 여부·앱 비밀번호) / 삭제 / 접속 테스트
    CLAUDE_ACCOUNT_CREATE = "CLAUDE_ACCOUNT_CREATE"
    CLAUDE_ACCOUNT_UPDATE = "CLAUDE_ACCOUNT_UPDATE"
    CLAUDE_ACCOUNT_DELETE = "CLAUDE_ACCOUNT_DELETE"
    CLAUDE_ACCOUNT_TEST = "CLAUDE_ACCOUNT_TEST"
    # 관제소 관리 화면: 서비스 덮어쓰기·추가·삭제 / 프로젝트 덮어쓰기·추가 / 상태 페이지 설정 / 프로젝트 초대 발급
    CONTROL_SERVICE_UPDATE = "CONTROL_SERVICE_UPDATE"
    CONTROL_SERVICE_CREATE = "CONTROL_SERVICE_CREATE"
    CONTROL_SERVICE_DELETE = "CONTROL_SERVICE_DELETE"
    CONTROL_PROJECT_UPDATE = "CONTROL_PROJECT_UPDATE"
    CONTROL_PROJECT_CREATE = "CONTROL_PROJECT_CREATE"
    CONTROL_STATUS_PAGE_UPDATE = "CONTROL_STATUS_PAGE_UPDATE"
    CONTROL_PROJECT_INVITE = "CONTROL_PROJECT_INVITE"
    # 관제소 프로젝트 썸네일: 업로드·주소 가져오기·삭제
    CONTROL_PROJECT_ICON_UPDATE = "CONTROL_PROJECT_ICON_UPDATE"
    CONTROL_PROJECT_ICON_DELETE = "CONTROL_PROJECT_ICON_DELETE"
    # 관제소 앱 확인할 일: 소스 추가·수정 / 소스 삭제 / 항목 덮어쓰기 / 연결 확인(저장 없음)
    CONTROL_APP_ATTENTION_SOURCE_SAVE = "CONTROL_APP_ATTENTION_SOURCE_SAVE"
    CONTROL_APP_ATTENTION_SOURCE_DELETE = "CONTROL_APP_ATTENTION_SOURCE_DELETE"
    CONTROL_APP_ATTENTION_ITEM_OVERRIDE = "CONTROL_APP_ATTENTION_ITEM_OVERRIDE"
    CONTROL_APP_ATTENTION_SOURCE_TEST = "CONTROL_APP_ATTENTION_SOURCE_TEST"
    # 관제소 프로젝트 알림 종류: 추가 / 삭제
    CONTROL_EVENT_KIND_CREATE = "CONTROL_EVENT_KIND_CREATE"
    CONTROL_EVENT_KIND_DELETE = "CONTROL_EVENT_KIND_DELETE"
    # 관제소 프로젝트 이벤트 토큰: 발급·교체 / 폐기 (상세는 project_id만, 토큰 값 없음)
    CONTROL_EVENT_TOKEN_ISSUE = "CONTROL_EVENT_TOKEN_ISSUE"
    CONTROL_EVENT_TOKEN_REVOKE = "CONTROL_EVENT_TOKEN_REVOKE"
    # 관제소 프로젝트 받을 곳: 추가 / 사용 전환 / 삭제 / 테스트 발송 (상세는 url_hint까지, URL 원문 없음)
    CONTROL_DESTINATION_CREATE = "CONTROL_DESTINATION_CREATE"
    CONTROL_DESTINATION_UPDATE = "CONTROL_DESTINATION_UPDATE"
    CONTROL_DESTINATION_DELETE = "CONTROL_DESTINATION_DELETE"
    CONTROL_DESTINATION_TEST = "CONTROL_DESTINATION_TEST"
    # AI 서버 공용 PG: DB 생성·삭제 / 계정 생성·비번 재발급·삭제 / 접속 권한 주기·빼기 (상세는 이름만, 비번 없음)
    AI_DB_DATABASE_CREATE = "AI_DB_DATABASE_CREATE"
    AI_DB_DATABASE_DELETE = "AI_DB_DATABASE_DELETE"
    AI_DB_ROLE_CREATE = "AI_DB_ROLE_CREATE"
    AI_DB_ROLE_PASSWORD_RESET = "AI_DB_ROLE_PASSWORD_RESET"
    AI_DB_ROLE_DELETE = "AI_DB_ROLE_DELETE"
    AI_DB_GRANT = "AI_DB_GRANT"
    AI_DB_REVOKE = "AI_DB_REVOKE"
    # AI 서버 공용 PG gbrain 팀 브레인: 준비 (상세는 DB·계정 이름만)
    AI_DB_GBRAIN_PREPARE = "AI_DB_GBRAIN_PREPARE"
    # 팀원 읽기 권한 주기·빼기: 기능 제거(#218), 과거 감사 기록 표시·검색용으로만 유지
    AI_DB_GBRAIN_READER_GRANT = "AI_DB_GBRAIN_READER_GRANT"
    AI_DB_GBRAIN_READER_REVOKE = "AI_DB_GBRAIN_READER_REVOKE"
    # gbrain HTTP 서버(MCP): 서비스 제어 / 관리자 화면 로그인 (1회용 링크·쿠키는 기록하지 않음)
    GBRAIN_START = "GBRAIN_START"
    GBRAIN_STOP = "GBRAIN_STOP"
    GBRAIN_RESTART = "GBRAIN_RESTART"
    GBRAIN_ADMIN_LOGIN = "GBRAIN_ADMIN_LOGIN"
    # gbrain MCP 기기 토큰: 발급 / 폐기 (상세는 이름·id·권한만, 토큰 원문 없음)
    GBRAIN_TOKEN_CREATE = "GBRAIN_TOKEN_CREATE"
    GBRAIN_TOKEN_REVOKE = "GBRAIN_TOKEN_REVOKE"
    # gbrain 팀 브레인 만들기 (#210)
    GBRAIN_TEAM_CREATE = "GBRAIN_TEAM_CREATE"
    # gbrain 팀원·팀원 키 (#221): 상세는 팀원 id·handle·브레인·토큰 id·권한만, 키 원문 없음
    GBRAIN_MEMBER_CREATE = "GBRAIN_MEMBER_CREATE"
    GBRAIN_MEMBER_UPDATE = "GBRAIN_MEMBER_UPDATE"
    GBRAIN_MEMBER_END = "GBRAIN_MEMBER_END"
    GBRAIN_MEMBER_KEY_CREATE = "GBRAIN_MEMBER_KEY_CREATE"
    GBRAIN_MEMBER_KEY_REVOKE = "GBRAIN_MEMBER_KEY_REVOKE"
    GBRAIN_MEMBER_KEY_REVEAL = "GBRAIN_MEMBER_KEY_REVEAL"
    GBRAIN_MEMBER_KEY_LINK = "GBRAIN_MEMBER_KEY_LINK"
    # AI 크레딧 장부: 항목 추가 / 수정 / 삭제 / 잔액 기록 (상세는 이름·금액, 비밀 없음)
    AI_CREDIT_ACCOUNT_CREATE = "AI_CREDIT_ACCOUNT_CREATE"
    AI_CREDIT_ACCOUNT_UPDATE = "AI_CREDIT_ACCOUNT_UPDATE"
    AI_CREDIT_ACCOUNT_DELETE = "AI_CREDIT_ACCOUNT_DELETE"
    AI_CREDIT_BALANCE_RECORD = "AI_CREDIT_BALANCE_RECORD"
    # AI 크레딧 자동 수집: 세션 올리기 / 세션 삭제 / 다시 로그인 / 지금 수집 (상세는 제공자·쿠키 개수, 세션 내용 없음)
    AI_CREDIT_SESSION_UPLOAD = "AI_CREDIT_SESSION_UPLOAD"
    AI_CREDIT_SESSION_DELETE = "AI_CREDIT_SESSION_DELETE"
    AI_CREDIT_SESSION_LOGIN = "AI_CREDIT_SESSION_LOGIN"
    AI_CREDIT_COLLECT_RUN = "AI_CREDIT_COLLECT_RUN"
    # SSH 키 (#238): 등록 / 이름·용도 변경 / 삭제 / 보관 암호문 받기 / 다시 잠그기 (지문·이름·용도만 기록)
    SSH_KEY_ADD = "SSH_KEY_ADD"
    SSH_KEY_UPDATE = "SSH_KEY_UPDATE"
    SSH_KEY_DELETE = "SSH_KEY_DELETE"
    SSH_KEY_VAULT_DOWNLOAD = "SSH_KEY_VAULT_DOWNLOAD"
    SSH_KEY_VAULT_REPLACE = "SSH_KEY_VAULT_REPLACE"


def record(category: AuditCategory, action: AuditAction, actor_ip: str, detail: dict = None, *,
           client_ip: str = None, proxy_chain: list = None, user_agent: str = None,
           success: bool = True) -> bool:
    url = get_audit_database_url()
    if not url:
        return False
    # client_ip 미지정 호출(백그라운드 등)도 체인 첫 항목으로 실제 IP를 채운다
    if client_ip is None and actor_ip:
        client_ip = actor_ip.split(',')[0].strip()
    try:
        conn = psycopg2.connect(url, connect_timeout=3)
        try:
            with conn, conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO audit_log (category, action, actor_ip, detail, "
                    "client_ip, proxy_chain, user_agent, success) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (category.value, action.value, actor_ip,
                     Json(detail) if detail is not None else None,
                     client_ip,
                     Json(proxy_chain) if proxy_chain else None,
                     user_agent, success),
                )
        finally:
            conn.close()
        return True
    except Exception as e:
        logger.warning(f'Audit record failed ({action}): {e}')
        return False


def list_logs(lines: int = 200) -> dict:
    """로그 뷰어 응답 형태로 최근 감사로그 반환 (오래된 것 → 최신 순)"""
    lines = min(int(lines), MAX_LIST_LINES)
    url = get_audit_database_url()
    result = {
        'source': 'audit',
        'log_file': _masked_location(url) if url else 'AUDIT_DATABASE_URL 미설정',
        'exists': False,
        'size_bytes': 0,
        'logs': [],
    }
    if not url:
        return result
    try:
        conn = psycopg2.connect(url, connect_timeout=3)
        try:
            with conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT occurred_at, actor_ip, action, detail, category FROM audit_log "
                    "ORDER BY occurred_at DESC, id DESC LIMIT %s",
                    (lines,),
                )
                rows = cur.fetchall()
        finally:
            conn.close()
        result['exists'] = True
        result['logs'] = [_format_line(*row) for row in reversed(rows)]
        return result
    except Exception as e:
        logger.warning(f'Audit list failed: {e}')
        return result


def query_logs(category: str = None, action: str = None, success: bool = None,
               search: str = None, limit: int = 100, before_id: int = None) -> dict:
    """전용 감사로그 페이지용 구조화 조회 (최신순, 키셋 페이징)"""
    limit = min(max(int(limit), 1), MAX_LIST_LINES)
    url = get_audit_database_url()
    result = {
        'available': False,
        'location': _masked_location(url) if url else 'AUDIT_DATABASE_URL 미설정',
        'rows': [],
        'has_more': False,
    }
    if not url:
        return result
    where, params = [], []
    if category:
        where.append('category = %s')
        params.append(category)
    if action:
        where.append('action = %s')
        params.append(action)
    if success is not None:
        where.append('success = %s')
        params.append(success)
    if before_id is not None:
        where.append('id < %s')
        params.append(before_id)
    if search:
        like = f'%{search}%'
        where.append('(client_ip ILIKE %s OR actor_ip ILIKE %s OR action ILIKE %s '
                     'OR detail::text ILIKE %s)')
        params.extend([like, like, like, like])
    sql = ('SELECT id, occurred_at, category, action, actor_ip, client_ip, '
           'proxy_chain, user_agent, success, detail FROM audit_log')
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    sql += ' ORDER BY id DESC LIMIT %s'
    params.append(limit + 1)  # 한 건 더 조회해 다음 페이지 유무 판정
    try:
        conn = psycopg2.connect(url, connect_timeout=3)
        try:
            with conn, conn.cursor() as cur:
                cur.execute(sql, tuple(params))
                rows = cur.fetchall()
        finally:
            conn.close()
        result['available'] = True
        result['has_more'] = len(rows) > limit
        for (row_id, occurred_at, cat, act, actor_ip, client_ip,
             proxy_chain, user_agent, ok, detail) in rows[:limit]:
            # 마이그레이션 전 기록은 client_ip가 비어 있으므로 체인 첫 항목으로 보정
            if not client_ip and actor_ip:
                client_ip = actor_ip.split(',')[0].strip()
            result['rows'].append({
                'id': row_id,
                'occurred_at': occurred_at.isoformat(),
                'category': cat,
                'action': act,
                'client_ip': client_ip,
                'proxy_chain': proxy_chain,
                'user_agent': user_agent,
                'success': ok,
                'detail': detail,
            })
        return result
    except Exception as e:
        logger.warning(f'Audit query failed: {e}')
        return result


def _format_line(occurred_at, actor_ip, action, detail, category=None) -> str:
    action_label = f'{category}/{action}' if category else action
    line = f'[{occurred_at.isoformat()}] {actor_ip} · {action_label}'
    if detail and isinstance(detail, dict):
        changed = detail.get('changed')
        if changed and isinstance(changed, dict):
            parts = []
            for key, value in changed.items():
                if isinstance(value, dict):
                    parts.append(f'{key}: {value.get("from")} → {value.get("to")}')
                else:
                    parts.append(f'{key}: {value}')
            return f'{line} ({", ".join(parts)})'
        # 대표 식별자 하나를 괄호로 노출 (보이스명, 엔진명, 항목 id 순)
        name = detail.get('name') or detail.get('engine') or detail.get('voice_id')
        if name:
            return f'{line} ({name})'
    return line


def _masked_location(url: str) -> str:
    """자격증명을 제거한 DB 위치 (뷰어의 파일 경로 자리에 표시)"""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ''
        port = f':{parts.port}' if parts.port else ''
        return f'{parts.scheme}://{host}{port}{parts.path}'
    except Exception:
        return 'postgresql://(masked)'
