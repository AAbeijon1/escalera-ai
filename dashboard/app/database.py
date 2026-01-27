import psycopg2
import logging
from app.config import DB_CONFIG

def get_db_connection():
    try:
        return psycopg2.connect(**DB_CONFIG)
    except Exception as e:
        logging.error(f"Error DB: {e}")
        raise Exception("Error conexión BD")

def ensure_alert_log_table():
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        # 1. Tabla de alertas enviadas (existente)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sent_alerts (
                event_id_in BIGINT PRIMARY KEY,
                patente TEXT,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # 2. NUEVA TABLA: Log de auditoría de limpieza (Memoria persistente)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ai_deep_clean_log (
                event_id BIGINT PRIMARY KEY,
                checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        conn.commit()
        conn.close()
        logging.info("Tablas de control (alertas y deep clean) verificadas.")
    except Exception as e:
        logging.error(f"Error iniciando tablas de control: {e}")