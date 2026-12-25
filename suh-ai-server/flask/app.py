"""
Flask OCR API
REST API for Ollama OCR service
"""
from flask import Flask, jsonify
from flask_swagger_ui import get_swaggerui_blueprint
from router.ocr_router import ocr_bp
from router.vision_router import vision_bp
from router.swagger_router import swagger_bp
from router.log_router import log_bp
from router.palworld_router import palworld_bp
from router.admin_router import admin_bp
from router.model_router import model_bp
from router.ko_benchmark_router import ko_bp
from router.ollama_router import ollama_bp
from router.tts_router import tts_bp
from router.system_router import system_bp
from router.audit_router import audit_bp
from router.sunshine_router import sunshine_bp
from router.claude_login_router import claude_login_bp
from router.control_tower_router import control_tower_bp
from router.ai_db_router import ai_db_bp
from router.gbrain_router import gbrain_bp
from router.gbrain_token_router import gbrain_token_bp
from router.gbrain_team_router import gbrain_team_bp
from router.gbrain_member_router import gbrain_member_bp
from router.ai_credit_router import ai_credit_bp
from router.ai_credit_collector_router import ai_credit_collector_bp
from router.ssh_key_router import ssh_key_bp
from router.wake_router import wake_bp
from config.app_config import SWAGGER_URL, API_URL
from config.logging_config import setup_logging

# Initialize Flask app
app = Flask(__name__)

# Setup logging
logger = setup_logging()

# Swagger UI configuration
swaggerui_blueprint = get_swaggerui_blueprint(
    SWAGGER_URL,
    API_URL,
    config={
        'app_name': "Flask OCR API"
    }
)
app.register_blueprint(swaggerui_blueprint, url_prefix=SWAGGER_URL)

# Register routers
app.register_blueprint(ocr_bp)
app.register_blueprint(vision_bp)
app.register_blueprint(swagger_bp)
app.register_blueprint(log_bp)
app.register_blueprint(palworld_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(model_bp)
app.register_blueprint(ko_bp)
app.register_blueprint(ollama_bp)
app.register_blueprint(tts_bp)
app.register_blueprint(system_bp)
app.register_blueprint(audit_bp)
app.register_blueprint(sunshine_bp)
app.register_blueprint(claude_login_bp)
app.register_blueprint(control_tower_bp)
app.register_blueprint(ai_db_bp)
app.register_blueprint(gbrain_bp)
app.register_blueprint(gbrain_token_bp)
app.register_blueprint(gbrain_team_bp)
app.register_blueprint(gbrain_member_bp)
app.register_blueprint(ai_credit_bp)
app.register_blueprint(ai_credit_collector_bp)
app.register_blueprint(ssh_key_bp)
app.register_blueprint(wake_bp)


@app.route('/health', methods=['GET'])
def health():
    """헬스체크 (deploy 스크립트·대시보드가 사용)"""
    return jsonify({'status': 'ok'}), 200


@app.errorhandler(404)
def not_found(error):
    """Handle 404 errors"""
    return jsonify({'error': 'Endpoint not found'}), 404


@app.errorhandler(500)
def internal_error(error):
    """Handle 500 errors"""
    return jsonify({'error': 'Internal server error'}), 500


if __name__ == '__main__':
    # Development mode only
    logger.warning("Running in development mode")
    logger.info("Flask OCR API starting on http://127.0.0.1:5000")
    app.run(host='127.0.0.1', port=5000, debug=True)
