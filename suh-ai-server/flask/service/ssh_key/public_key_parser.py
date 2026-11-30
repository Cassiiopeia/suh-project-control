"""
OpenSSH 공개 키 한 줄 검사: 형식, 종류, 비밀 키·옵션 접두어 거부, SHA256 지문 계산
허용 종류 6개: ed25519, ecdsa 256/384/521, rsa(2048비트 이상), 보안 키(sk) 2종
"""
import base64
import binascii
import hashlib
import re
import struct
from dataclasses import dataclass

from config.ssh_key_config import MAX_LABEL_LENGTH, MAX_PUBLIC_KEY_LINE_LENGTH
from service.ssh_key.ssh_key_errors import (
    CODE_INVALID_LABEL, CODE_INVALID_PUBLIC_KEY, CODE_OPTIONS_REJECTED, CODE_PRIVATE_KEY_REJECTED,
    CODE_UNSUPPORTED_KEY_TYPE, CODE_WEAK_RSA_KEY, SshKeyError)

KEY_TYPE_ED25519 = 'ssh-ed25519'
KEY_TYPE_RSA = 'ssh-rsa'
KEY_TYPE_SK_ED25519 = 'sk-ssh-ed25519@openssh.com'
KEY_TYPE_SK_ECDSA = 'sk-ecdsa-sha2-nistp256@openssh.com'
# ecdsa 종류 > blob 안 곡선 이름
ECDSA_CURVE_BY_KEY_TYPE = {
    'ecdsa-sha2-nistp256': 'nistp256',
    'ecdsa-sha2-nistp384': 'nistp384',
    'ecdsa-sha2-nistp521': 'nistp521',
}
ALLOWED_KEY_TYPES = (KEY_TYPE_ED25519, KEY_TYPE_RSA, KEY_TYPE_SK_ED25519, KEY_TYPE_SK_ECDSA,
                     *ECDSA_CURVE_BY_KEY_TYPE.keys())
ED25519_PUBLIC_KEY_BYTES = 32
MIN_RSA_BITS = 2048

# 비밀 키로 보이는 표시 (PEM·OpenSSH·PuTTY)
PRIVATE_KEY_MARKERS = ('PRIVATE KEY', 'PuTTY-User-Key-File')
# authorized_keys 옵션 접두어로 보이는 첫 단어 (command=, from=, no-pty, restrict 등)
OPTION_PREFIX_PATTERN = re.compile(r'^(?:[a-z-]+=|no-|restrict|cert-authority|permit|environment|from|command|'
                                   r'principals|expiry-time|tunnel|agent-forwarding|pty|user-rc|verify-required)',
                                   re.IGNORECASE)
# 이름 허용 문자: 한글·영문·숫자·공백·- _ . @ ( )
LABEL_ALLOWED_PATTERN = re.compile(r'^[0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ _.@()\-]+$')


@dataclass(frozen=True)
class ParsedPublicKey:
    """검사 통과한 공개 키: 종류, blob(base64), 지문, 원래 주석, 비트 수(rsa만)"""
    key_type: str
    blob_base64: str
    fingerprint: str
    comment: str
    rsa_bits: int | None = None

    def to_authorized_keys_line(self, label: str) -> str:
        return f'{self.key_type} {self.blob_base64} {label}'.rstrip()


def parse_public_key_line(raw_text) -> ParsedPublicKey:
    """붙여넣은 글 > ParsedPublicKey (실패 시 SshKeyError)"""
    text = _require_single_line(raw_text)
    key_type, blob_base64, comment = _split_fields(text)
    blob = decode_key_blob(blob_base64)
    rsa_bits = _validate_blob(key_type, blob)
    return ParsedPublicKey(key_type=key_type, blob_base64=blob_base64, fingerprint=compute_fingerprint(blob),
                           comment=comment, rsa_bits=rsa_bits)


def compute_fingerprint(blob: bytes) -> str:
    """ssh-keygen -l 과 같은 모양: SHA256:<base64, 패딩 없음>"""
    digest = hashlib.sha256(blob).digest()
    return 'SHA256:' + base64.b64encode(digest).decode('ascii').rstrip('=')


def normalize_label(raw_label) -> str:
    """이름 검사: 앞뒤 공백 제거, 연속 공백 1칸, 허용 문자, 1~64자"""
    if not isinstance(raw_label, str):
        raise SshKeyError('키 이름을 써 주세요.', CODE_INVALID_LABEL)
    label = ' '.join(raw_label.split())
    if not label or len(label) > MAX_LABEL_LENGTH:
        raise SshKeyError(f'키 이름은 1~{MAX_LABEL_LENGTH}자로 써 주세요.', CODE_INVALID_LABEL)
    if not LABEL_ALLOWED_PATTERN.match(label):
        raise SshKeyError('키 이름에는 한글, 영문, 숫자, 공백, - _ . @ ( ) 만 쓸 수 있어요.', CODE_INVALID_LABEL)
    return label


def _require_single_line(raw_text) -> str:
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise SshKeyError('공개 키(.pub) 한 줄을 붙여 넣어 주세요.', CODE_INVALID_PUBLIC_KEY)
    if len(raw_text) > MAX_PUBLIC_KEY_LINE_LENGTH:
        raise SshKeyError('공개 키가 너무 길어요. .pub 파일 한 줄만 붙여 넣어 주세요.', CODE_INVALID_PUBLIC_KEY)
    # 비밀 키 검사를 줄 수 검사보다 먼저 (여러 줄 비밀 키를 정확한 이유로 거부)
    if any(marker in raw_text for marker in PRIVATE_KEY_MARKERS):
        raise SshKeyError('비밀 키는 받지 않아요. 끝이 .pub 인 공개 키 파일 내용을 붙여 넣어 주세요.',
                          CODE_PRIVATE_KEY_REJECTED)
    text = raw_text.strip()
    if '\n' in text or '\r' in text:
        raise SshKeyError('공개 키는 한 번에 한 줄만 등록할 수 있어요.', CODE_INVALID_PUBLIC_KEY)
    return text


def _split_fields(text: str) -> tuple[str, str, str]:
    fields = text.split(None, 2)
    key_type = fields[0]
    if key_type not in ALLOWED_KEY_TYPES:
        if OPTION_PREFIX_PATTERN.match(key_type) or '=' in key_type or ',' in key_type or '"' in key_type:
            raise SshKeyError('앞에 옵션(command=, from= 등)이 붙은 줄은 받지 않아요. 키 종류로 시작하는 줄만 넣어 주세요.',
                              CODE_OPTIONS_REJECTED)
        raise SshKeyError('지원하지 않는 키 종류예요. ssh-keygen -t ed25519 로 만든 키를 써 주세요.',
                          CODE_UNSUPPORTED_KEY_TYPE)
    if len(fields) < 2:
        raise SshKeyError('키 값이 빠졌어요. .pub 파일 한 줄 전체를 붙여 넣어 주세요.', CODE_INVALID_PUBLIC_KEY)
    comment = fields[2].strip() if len(fields) == 3 else ''
    return key_type, fields[1], comment


def decode_key_blob(blob_base64: str) -> bytes:
    try:
        return base64.b64decode(blob_base64, validate=True)
    except (binascii.Error, ValueError):
        raise SshKeyError('키 값이 올바른 형식이 아니에요. 복사할 때 잘리지 않았는지 확인해 주세요.',
                          CODE_INVALID_PUBLIC_KEY) from None


def _validate_blob(key_type: str, blob: bytes) -> int | None:
    """blob 안 구조 검사: 첫 문자열 = 종류, 종류별 필드, 남는 바이트 없음 > rsa 비트 수"""
    reader = _BlobReader(blob)
    if reader.read_string() != key_type.encode('ascii'):
        raise SshKeyError('키 종류와 키 값이 서로 맞지 않아요.', CODE_INVALID_PUBLIC_KEY)
    rsa_bits = None
    if key_type in (KEY_TYPE_ED25519, KEY_TYPE_SK_ED25519):
        if len(reader.read_string()) != ED25519_PUBLIC_KEY_BYTES:
            raise SshKeyError('ed25519 키 길이가 맞지 않아요.', CODE_INVALID_PUBLIC_KEY)
    elif key_type in ECDSA_CURVE_BY_KEY_TYPE or key_type == KEY_TYPE_SK_ECDSA:
        expected_curve = ECDSA_CURVE_BY_KEY_TYPE.get(key_type, 'nistp256')
        if reader.read_string() != expected_curve.encode('ascii') or not reader.read_string():
            raise SshKeyError('ecdsa 키 곡선 정보가 맞지 않아요.', CODE_INVALID_PUBLIC_KEY)
    elif key_type == KEY_TYPE_RSA:
        reader.read_string()  # 공개 지수 e
        modulus = reader.read_string()
        rsa_bits = int.from_bytes(modulus, 'big').bit_length()
        if rsa_bits < MIN_RSA_BITS:
            raise SshKeyError(f'RSA 키는 {MIN_RSA_BITS}비트 이상만 받아요. ed25519 키를 새로 만들어 주세요.',
                              CODE_WEAK_RSA_KEY)
    if key_type.startswith('sk-'):
        reader.read_string()  # 보안 키 application (예: ssh:)
    if not reader.is_finished():
        raise SshKeyError('키 값 끝에 알 수 없는 내용이 있어요.', CODE_INVALID_PUBLIC_KEY)
    return rsa_bits


class _BlobReader:
    """SSH wire 형식 읽기: uint32 길이 + 바이트"""

    def __init__(self, blob: bytes):
        self._blob = blob
        self._offset = 0

    def read_string(self) -> bytes:
        if self._offset + 4 > len(self._blob):
            raise SshKeyError('키 값이 중간에 잘렸어요.', CODE_INVALID_PUBLIC_KEY)
        (length,) = struct.unpack('>I', self._blob[self._offset:self._offset + 4])
        start = self._offset + 4
        end = start + length
        if end > len(self._blob):
            raise SshKeyError('키 값이 중간에 잘렸어요.', CODE_INVALID_PUBLIC_KEY)
        self._offset = end
        return self._blob[start:end]

    def is_finished(self) -> bool:
        return self._offset == len(self._blob)
