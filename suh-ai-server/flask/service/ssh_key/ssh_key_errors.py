"""
SSH 키 관리 오류: 사용자 문구(해요체) + 에러 코드 + HTTP 상태
"""


class SshKeyError(Exception):
    def __init__(self, message: str, code: str, status_code: int = 400):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


# 에러 코드 목록 (화면에 문구와 함께 표시)
CODE_INVALID_PUBLIC_KEY = 'SSHKEY-001'
CODE_PRIVATE_KEY_REJECTED = 'SSHKEY-002'
CODE_OPTIONS_REJECTED = 'SSHKEY-003'
CODE_UNSUPPORTED_KEY_TYPE = 'SSHKEY-004'
CODE_DUPLICATE_KEY = 'SSHKEY-005'
CODE_INVALID_LABEL = 'SSHKEY-006'
CODE_KEY_NOT_FOUND = 'SSHKEY-007'
CODE_LAST_KEY = 'SSHKEY-008'
CODE_INVALID_VAULT = 'SSHKEY-009'
CODE_VAULT_NOT_FOUND = 'SSHKEY-010'
CODE_FILE_WRITE_FAILED = 'SSHKEY-011'
CODE_FILE_READ_FAILED = 'SSHKEY-012'
CODE_INVALID_REQUEST = 'SSHKEY-013'
CODE_INVALID_ROLE = 'SSHKEY-014'
CODE_WEAK_RSA_KEY = 'SSHKEY-015'
