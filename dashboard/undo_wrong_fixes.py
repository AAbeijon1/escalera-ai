
import sys
import re
from app.database import get_db_connection
from psycopg2.extras import RealDictCursor

def undo_bad_corrections():
    print("Iniciando reversión de correcciones incorrectas...")
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # 1. Encontrar overrides que terminen en '?'
            # (Unión con events para ver la patente original)
            sql = """
                SELECT o.event_id, e.patente_norm, o.user_plate
                FROM events_user_override o
                JOIN events e ON o.event_id = e.event_id
                WHERE o.user_plate LIKE '%?'
            """
            cur.execute(sql)
            candidates = cur.fetchall()
            
            reverted_count = 0
            
            for row in candidates:
                orig = row['patente_norm']
                curr = row['user_plate']
                
                # Regla Estricta: Si la original NO cumple LLdddLL, fue un error
                if not re.match(r"^LL\d{3}LL$", orig):
                    print(f"REVIRTIENDO ERROR: {orig} -> {curr} (Eliminando override)")
                    with conn.cursor() as del_cur:
                        del_cur.execute("DELETE FROM events_user_override WHERE event_id = %s", (row['event_id'],))
                    reverted_count += 1
                else:
                    print(f"CORRECTO (MANTENER): {orig} -> {curr}")
            
            conn.commit()
            print(f"--- FIN ---\nTotal revertidos: {reverted_count}")
            
    except Exception as e:
        print(f"Error critico: {e}")
        conn.rollback()
    finally:
        conn.close()

if __name__ == "__main__":
    undo_bad_corrections()
