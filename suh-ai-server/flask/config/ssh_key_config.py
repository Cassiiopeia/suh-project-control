"""
SSH 키 관리 설정 (#238): authorized_keys 위치, 백업, 보관함 DB, 키 용도, 마지막 사용 스캔
sshd_config 에 Match Group administrators 블록이 없어 관리자 계정도 사용자 폴더의 authorized_keys 를 읽음
"""
import os

_FLASK_ROOT_DIRECTORY = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# .env: 관리할 authorized_keys 경로 (없으면 기본값)
ENV_AUTHORIZED_KEYS_PATH = 'SSH_AUTHORIZED_KEYS_PATH'
DEFAULT_AUTHORIZED_KEYS_PATH = r'C:\Users\kimchi\.ssh\authorized_keys'
# authorized_keys 파일 ACL: 이 계정에 읽기·쓰기 (SYSTEM, Administrators 는 항상 포함)
ENV_AUTHORIZED_KEYS_OWNER = 'SSH_AUTHORIZED_KEYS_OWNER'
DEFAULT_AUTHORIZED_KEYS_OWNER = 'kimchi'

# 접속 안내에 쓰는 외부 주소: NAS 포트 포워딩 > Windows sshd, 로그인 계정
PUBLIC_SSH_HOST = 'suh-project.synology.me'
PUBLIC_SSH_PORT = 2023
SSH_LOGIN_USER = 'kimchi'

# 백업: {백업 폴더}/authorized_keys_{yyyyMMddHHmmss}, 최근 개수만 유지
ENV_BACKUP_DIRECTORY = 'SSH_AUTHORIZED_KEYS_BACKUP_DIR'
DEFAULT_BACKUP_DIRECTORY = r'C:\AI\backup\ssh-authorized-keys'
BACKUP_KEEP_COUNT = 30

# 보관함 DB: 관제소 data 아래 전용 폴더 (폴더 ACL 을 SYSTEM·Administrators 로 좁혀 저널 파일까지 상속)
VAULT_DATABASE_PATH = os.path.join(_FLASK_ROOT_DIRECTORY, 'data', 'ssh-key-vault', 'ssh_key_vault.db')

# 키 용도: 일반 컴퓨터 / 자동 배포(CI) / 터널·자동 접속 (배포·터널은 삭제 시 한 번 더 경고)
KEY_ROLE_COMPUTER = 'computer'
KEY_ROLE_CI_DEPLOY = 'ci_deploy'
KEY_ROLE_TUNNEL = 'tunnel'
KEY_ROLES = (KEY_ROLE_COMPUTER, KEY_ROLE_CI_DEPLOY, KEY_ROLE_TUNNEL)
PROTECTED_KEY_ROLES = (KEY_ROLE_CI_DEPLOY, KEY_ROLE_TUNNEL)
# 이 시간 안에 접속한 키는 "지금 쓰는 중"으로 보고 삭제 시 경고
RECENTLY_USED_WARNING_HOURS = 24

# 입력 크기 상한: 공개 키 한 줄, 이름, 보관 암호문 (base64)
MAX_PUBLIC_KEY_LINE_LENGTH = 16384
MAX_LABEL_LENGTH = 64
MAX_VAULT_CIPHERTEXT_LENGTH = 16384

# 보관 암호화 규격 (브라우저에서 암호화, 서버는 형식만 검사)
VAULT_FORMAT_VERSION = 1
VAULT_KDF_NAME = 'PBKDF2-SHA256'
VAULT_MIN_KDF_ITERATIONS = 600000
VAULT_CIPHER_NAME = 'AES-256-GCM'

# sshd 접속 기록 스캔: OpenSSH/Operational 로그, 최소 간격, 한 번에 읽는 최신 건수(약 10초), 제한 시간
SSHD_LOG_NAME = 'OpenSSH/Operational'
LOGIN_SCAN_MIN_INTERVAL_SECONDS = 120
LOGIN_SCAN_MAX_EVENTS = 50000
LOGIN_SCAN_TIMEOUT_SECONDS = 60


def get_authorized_keys_path() -> str:
    return os.environ.get(ENV_AUTHORIZED_KEYS_PATH) or DEFAULT_AUTHORIZED_KEYS_PATH


def get_authorized_keys_owner() -> str:
    return os.environ.get(ENV_AUTHORIZED_KEYS_OWNER) or DEFAULT_AUTHORIZED_KEYS_OWNER


def get_backup_directory() -> str:
    return os.environ.get(ENV_BACKUP_DIRECTORY) or DEFAULT_BACKUP_DIRECTORY


def describe_page_settings() -> dict:
    """관리 화면 안내 값 (접속 주소·용도 목록·보관 KDF 반복 수)"""
    return {'host': PUBLIC_SSH_HOST, 'port': PUBLIC_SSH_PORT, 'user': SSH_LOGIN_USER,
            'roles': list(KEY_ROLES), 'protected_roles': list(PROTECTED_KEY_ROLES),
            'recently_used_hours': RECENTLY_USED_WARNING_HOURS, 'vault_min_iterations': VAULT_MIN_KDF_ITERATIONS}
