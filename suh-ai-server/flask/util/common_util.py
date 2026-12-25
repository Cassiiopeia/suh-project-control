"""
Common utility functions for image processing
"""
import base64
import ipaddress
import socket
import tempfile
import os
import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
import logging
from typing import Optional
from urllib.parse import urljoin
from urllib3.util import parse_url

logger = logging.getLogger(__name__)


MAX_IMAGE_REDIRECTS = 5


def _require_public_url(url: str):
    """외부 주소만 허용 (내부 주소는 nginx 키 검사를 거치지 않고 관리 기능에 닿음). 아니면 ValueError"""
    host = parse_url(url).host
    if not host:
        raise ValueError("image_url is not allowed")
    try:
        resolved = socket.getaddrinfo(host.strip('[]'), None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise ValueError("image_url is not allowed") from None
    for entry in resolved:
        address = ipaddress.ip_address(entry[4][0].split('%')[0])
        address = getattr(address, 'ipv4_mapped', None) or address
        if not address.is_global:
            raise ValueError("image_url is not allowed")


def _require_public_peer(connected_socket):
    """실제로 연결된 주소 확인 (검사 뒤 이름이 내부 주소로 다시 풀려도 요청을 보내기 전에 끊음)"""
    address = ipaddress.ip_address(connected_socket.getpeername()[0].split('%')[0])
    address = getattr(address, 'ipv4_mapped', None) or address
    if not address.is_global:
        connected_socket.close()
        raise ValueError("image_url is not allowed")
    return connected_socket


class _PublicHTTPConnection(HTTPConnection):
    def _new_conn(self):
        return _require_public_peer(super()._new_conn())


class _PublicHTTPSConnection(HTTPSConnection):
    def _new_conn(self):
        return _require_public_peer(super()._new_conn())


class _PublicHTTPPool(HTTPConnectionPool):
    ConnectionCls = _PublicHTTPConnection


class _PublicHTTPSPool(HTTPSConnectionPool):
    ConnectionCls = _PublicHTTPSConnection


class _PublicOnlyAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {'http': _PublicHTTPPool, 'https': _PublicHTTPSPool}


def _open_public_session() -> requests.Session:
    session = requests.Session()
    # 환경 프록시를 거치면 연결 상대 확인이 불가
    session.trust_env = False
    session.mount('http://', _PublicOnlyAdapter())
    session.mount('https://', _PublicOnlyAdapter())
    return session


def download_image_from_url(url: str, timeout: int = 30) -> bytes:
    """
    Download image from URL
    
    Args:
        url: Image URL
        timeout: Request timeout in seconds
        
    Returns:
        Image content as bytes
        
    Raises:
        requests.RequestException: If download fails
        ValueError: If the address is not public
    """
    logger.info(f"Downloading image from URL: {url}")
    # 리다이렉트 대상도 같은 검사를 받도록 직접 따라감
    with _open_public_session() as session:
        for _ in range(MAX_IMAGE_REDIRECTS + 1):
            _require_public_url(url)
            response = session.get(url, timeout=timeout, allow_redirects=False)
            if not response.is_redirect:
                break
            url = urljoin(url, response.headers['Location'])
        else:
            raise ValueError("image_url redirects too many times")
    response.raise_for_status()
    return response.content


def save_bytes_to_temp_file(content: bytes, suffix: str = '.jpg') -> str:
    """
    Save bytes content to temporary file
    
    Args:
        content: File content as bytes
        suffix: File suffix (e.g., '.jpg', '.png')
        
    Returns:
        Path to temporary file
        
    Raises:
        IOError: If file write fails
    """
    temp_file = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    try:
        temp_file.write(content)
        temp_file.close()
        return temp_file.name
    except Exception as e:
        if temp_file:
            temp_file.close()
            if os.path.exists(temp_file.name):
                os.unlink(temp_file.name)
        raise


def file_to_base64(file_path: str) -> str:
    """
    Convert file to base64 encoded string
    
    Args:
        file_path: Path to file
        
    Returns:
        Base64 encoded string
        
    Raises:
        FileNotFoundError: If file not found
        IOError: If file read fails
    """
    logger.info(f"Encoding file to base64: {file_path}")
    with open(file_path, 'rb') as f:
        return base64.b64encode(f.read()).decode('utf-8')


def bytes_to_base64(content: bytes) -> str:
    """
    Convert bytes to base64 encoded string
    
    Args:
        content: File content as bytes
        
    Returns:
        Base64 encoded string
    """
    return base64.b64encode(content).decode('utf-8')


def base64_to_file(base64_string: str, output_path: str) -> None:
    """
    Convert base64 string to file
    
    Args:
        base64_string: Base64 encoded string
        output_path: Path to save file
        
    Raises:
        ValueError: If base64 string is invalid
        IOError: If file write fails
    """
    try:
        decoded = base64.b64decode(base64_string)
        with open(output_path, 'wb') as f:
            f.write(decoded)
        logger.info(f"Base64 decoded and saved to: {output_path}")
    except Exception as e:
        raise ValueError(f"Invalid base64 string: {str(e)}")


def clean_base64_string(base64_string: str) -> str:
    """
    Clean base64 string by removing data URL prefix and whitespace
    
    Args:
        base64_string: Base64 string (may include data URL prefix)
        
    Returns:
        Cleaned base64 string
        
    Raises:
        ValueError: If base64 string is invalid after cleaning
    """
    if not base64_string or not isinstance(base64_string, str):
        raise ValueError("Base64 string must be a non-empty string")
    
    # Strip whitespace
    cleaned = base64_string.strip()
    
    # Remove data URL prefix if present (e.g., "data:image/jpeg;base64,...")
    if cleaned.startswith('data:'):
        if ',' in cleaned:
            cleaned = cleaned.split(',', 1)[1].strip()
        else:
            raise ValueError("Invalid data URL format - missing comma separator")
    
    # Validate non-empty after processing
    if not cleaned:
        raise ValueError("Empty base64 string after cleaning")
    
    return cleaned


def validate_url(url: str) -> bool:
    """
    Validate URL format
    
    Args:
        url: URL string to validate
        
    Returns:
        True if valid URL format, False otherwise
    """
    if not url or not isinstance(url, str):
        return False
    
    url = url.strip()
    return url.startswith(('http://', 'https://'))

