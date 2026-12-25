"""
매직 패킷 만들기와 UDP 전송
전송 위치를 바꿀 때(대상과 같은 네트워크의 기기가 대신 보내기) 이 모듈의 send 만 교체
"""
import socket
import time

MAGIC_PACKET_HEADER = b'\xff' * 6
MAC_REPEAT_COUNT = 16
# UDP 는 도착을 알 수 없어 여러 번 전송
SEND_REPEAT_COUNT = 3
SEND_INTERVAL_SECONDS = 0.1


def build_magic_packet(mac_address: str) -> bytes:
    """AA:BB:CC:DD:EE:FF > FF 6바이트 + MAC 6바이트 16회 (102바이트)"""
    return MAGIC_PACKET_HEADER + bytes.fromhex(mac_address.replace(':', '')) * MAC_REPEAT_COUNT


def send(mac_address: str, host: str, port: int):
    """주소 해석 > 브로드캐스트 허용 소켓 > 반복 전송. 실패는 OSError"""
    packet = build_magic_packet(mac_address)
    target = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_socket:
        udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for attempt in range(SEND_REPEAT_COUNT):
            if attempt:
                time.sleep(SEND_INTERVAL_SECONDS)
            udp_socket.sendto(packet, target)
