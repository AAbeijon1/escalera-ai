#!/usr/bin/env python3
"""
Script de limpieza: elimina de 'objects' los track_id que ya fueron procesados
(es decir, que ya existen en 'tracking' o en 'events').
Ejecutar periódicamente con cron (ej: cada 5 minutos).
"""
import os
import sys
import logging
from datetime import datetime
from dotenv import load_dotenv
import psycopg2

# Configuración
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(SCRIPT_DIR, '../events/.env'))  # Reutiliza la configuración de events

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)

# Conexión a la base de datos
DB_CONFIG = {
    'host': os.getenv('DB_HOST'),
    'port': os.getenv('DB_PORT'),
    'database': os.getenv('DB_NAME'),
    'user': os.getenv('DB_USER'),
    'password': os.getenv('DB_PASSWORD'),
}

def cleanup_processed_objects(conn):
    """
    Borra de 'objects' todos los track_id que:
      - ya existan en 'tracking' (porque OCR ya los leyó), o
      - ya existan en 'events' (porque ya se consolidaron).
    """
    with conn.cursor() as cur:
        cur.execute("""
            DELETE FROM objects
            WHERE track_id IN (
                  SELECT track_id FROM tracking
                  UNION
                  SELECT track_id FROM events
            )
        """)
        deleted = cur.rowcount
        logger.info(f"🧹 Eliminados {deleted} registros de 'objects' ya procesados "
                   f"(track_id presentes en tracking o events)")
        return deleted

def main():
    try:
        with psycopg2.connect(**DB_CONFIG) as conn:
            logger.info("🚀 Iniciando limpieza de objetos procesados")

            deleted_objects = cleanup_processed_objects(conn)

            if deleted_objects > 0:
                conn.commit()
                logger.info(f"✅ Limpieza completada. {deleted_objects} registros eliminados.")
            else:
                conn.commit()
                logger.info("✅ Sin objetos procesados que limpiar.")

    except Exception as e:
        logger.error(f"❌ Error durante la limpieza: {e}", exc_info=True)
        sys.exit(1)

if __name__ == "__main__":
    main()