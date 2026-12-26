"""
Production server runner for Flask OCR API
Uses Waitress WSGI server (Windows compatible)
"""
from waitress import serve
from app import app
import logging
import os
import threading

from config.logging_config import create_rotating_file_handler

# Create logs directory if not exists
logs_dir = os.path.join(os.path.dirname(__file__), 'logs')
if not os.path.exists(logs_dir):
    os.makedirs(logs_dir)

# Configure logging
log_file = os.path.join(logs_dir, 'flask_ocr.log')
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        create_rotating_file_handler(log_file),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

if __name__ == '__main__':
    logger.info("=" * 50)
    logger.info("Starting Flask OCR API (Production Mode)")
    logger.info("=" * 50)
    logger.info(f"Server: http://127.0.0.1:5000")
    logger.info(f"Nginx Proxy: http://your-server:11436")
    logger.info(f"Log file: {log_file}")
    logger.info("=" * 50)

    # 감사로그 DB 마이그레이션 (yoyo — 실패해도 기동 계속)
    from config.db_config import apply_migrations
    apply_migrations()

    # 감사로그 보관 정리 (365일 초과 삭제, 하루 1회, daemon thread — 실패해도 기동 계속)
    from service.audit_retention_service import AUDIT_LOG_RETENTION_DAYS, start_audit_retention
    start_audit_retention()
    logger.info(f"Audit log retention started ({AUDIT_LOG_RETENTION_DAYS} days, daily purge)")

    # 팰월드 접속/퇴장 이벤트 폴러 + 메트릭 히스토리 적재 (daemon thread)
    from service.palworld_service import PalworldService
    from service.palworld_event_poller import PalworldEventPoller
    from service.palworld_metrics_history import metrics_history
    PalworldEventPoller(PalworldService(), metrics_history=metrics_history).start()
    logger.info("Palworld event poller started (10s interval, metrics history on)")

    # 시스템 리소스 메트릭 폴러 (daemon thread) — 대시보드 CPU/MEM/GPU 카드용
    from service.system_metrics_service import SystemMetricsPoller
    SystemMetricsPoller().start()
    logger.info("System metrics poller started (10s interval)")

    # 팰월드 서버 바이너리 새 빌드 자동 감지 (daemon thread)
    from service import palworld_updater
    threading.Thread(target=palworld_updater.auto_check_loop, daemon=True,
                     name='palworld-update-checker').start()
    logger.info("Palworld auto-update checker started")

    # 관제소 서비스 감시 폴러 + 디스코드 동기화 1회 (daemon thread, 실패해도 서버 기동 계속)
    try:
        from config.control_tower_config import POLL_INTERVAL_SECONDS
        from service.control_tower.bootstrap import start_control_tower
        start_control_tower()
        logger.info(f"[control-tower bootstrap] poller started ({POLL_INTERVAL_SECONDS}s interval)")
    except Exception as e:
        logger.warning(f"[control-tower bootstrap] start failed : {type(e).__name__}")

    # AI 크레딧 자동 수집 (#237, daemon thread — 세션 없으면 아무 일도 하지 않음, 실패해도 서버 기동 계속)
    try:
        from config.ai_credit_collector_config import COLLECT_CHECK_INTERVAL_SECONDS, COLLECT_INTERVAL_SECONDS
        from service.ai_credit_collector_service import start_ai_credit_collection
        start_ai_credit_collection()
        logger.info(f"[ai credit collect] scheduler started (check every {COLLECT_CHECK_INTERVAL_SECONDS}s, "
                    f"read every {COLLECT_INTERVAL_SECONDS}s)")
    except Exception as e:
        logger.warning(f"[ai credit collect] start failed : {type(e).__name__}")

    # AI 크레딧 디스코드 알림 (#248, daemon thread — 실패해도 서버 기동 계속)
    try:
        from config.ai_credit_alert_config import CHECK_INTERVAL_SECONDS
        from service.ai_credit_alert_service import start_ai_credit_alerts
        start_ai_credit_alerts()
        logger.info(f"[ai credit alert] scheduler started ({CHECK_INTERVAL_SECONDS}s interval)")
    except Exception as e:
        logger.warning(f"[ai credit alert] start failed : {type(e).__name__}")

    # Start production server
    serve(
        app,
        host='127.0.0.1',  # 같은 PC 의 nginx·감시만 접속 (키 검사는 nginx)
        port=5000,
        threads=16,  # TTS 합성 등 장시간 요청과 폴링이 겹쳐도 여유 있게
        # 기본 120초로는 벤치마크 중 reasoning 모델 추론이 끝나기 전에 연결이 끊긴다.
        # 상위 Nginx(1800s) 및 Ollama 벤치마크 클라이언트 상한과 맞춘다.
        channel_timeout=1800,
        url_scheme='http',
        # waitress 3.x 기본값 True > X-Forwarded-For 삭제 > 감사로그 IP 127.0.0.1 (#186)
        # nginx 가 넘긴 원본 헤더 유지, IP 해석은 util/audit_helper.client_info 가 담당
        clear_untrusted_proxy_headers=False,
    )
