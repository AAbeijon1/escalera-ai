import os
import psycopg2
from dotenv import load_dotenv

load_dotenv("/srv/dashboard/.env")

DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'database': os.getenv('DB_NAME', 'escalera'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', ''),
}

def init_db():
    print("🛠️  Creando tabla de memoria persistente para IA...")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()
        
        # Crear tabla si no existe
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ai_deep_clean_log (
                event_id BIGINT PRIMARY KEY,
                checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        
        conn.commit()
        print("✅ Tabla 'ai_deep_clean_log' verificada/creada exitosamente.")
        
        # Verificar cuántos registros tiene actualmente
        cur.execute("SELECT COUNT(*) FROM ai_deep_clean_log;")
        count = cur.fetchone()[0]
        print(f"📊 Registros memorizados actualmente: {count}")
        
        cur.close()
        conn.close()
    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    init_db()