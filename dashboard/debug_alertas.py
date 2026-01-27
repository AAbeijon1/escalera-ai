import os
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

# Cargar configuración
load_dotenv("/srv/dashboard/.env")

DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'database': os.getenv('DB_NAME', 'escalera'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', ''),
}

def check_patente(patente):
    print(f"\n--- ANALIZANDO PATENTE: {patente} ---")
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # 1. Ver eventos crudos de los últimos 2 días
        sql = """
        SELECT event_id, event_timestamp, direccion, has_escalera, 
               LENGTH(img_auto) as img_len, LENGTH(img_auto_thumb) as thumb_len
        FROM events 
        WHERE patente_norm = %s 
        ORDER BY event_timestamp DESC 
        LIMIT 5
        """
        cur.execute(sql, (patente,))
        rows = cur.fetchall()
        
        if not rows:
            print("❌ No se encontraron eventos en la tabla 'events'.")
        
        for r in rows:
            ts = r['event_timestamp']
            dire = r['direccion']
            esc = "CON" if r['has_escalera'] else "SIN"
            img = "✅ Foto OK" if r['img_len'] else ("⚠️ Solo Thumb" if r['thumb_len'] else "❌ SIN FOTO")
            print(f"ID: {r['event_id']} | Hora: {ts} | Dir: {dire} | Esc: {esc} | {img}")

        # 2. Ver si hay overrides (correcciones manuales previas)
        cur.execute("""
        SELECT e.event_id, o.user_has_escalera, o.user_direction 
        FROM events_user_override o
        JOIN events e ON e.event_id = o.event_id
        WHERE e.patente_norm = %s
        """, (patente,))
        overrides = cur.fetchall()
        if overrides:
            print(f"ℹ️ Overrides encontrados: {overrides}")
        else:
            print("ℹ️ Sin overrides manuales.")

    except Exception as e:
        print(f"Error: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    check_patente('LNR686')
    check_patente('AF279AE')