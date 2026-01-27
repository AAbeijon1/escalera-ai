
import os
from app.database import get_db_connection
from psycopg2.extras import RealDictCursor

def check_fixes():
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Query to find events overridden with a plate ending in '?'
            # and show the original plate to verify it was LL000LL
            sql = """
                SELECT e.event_id, e.event_timestamp, e.patente_norm as original, o.user_plate as corrected
                FROM events e
                JOIN events_user_override o ON e.event_id = o.event_id
                WHERE o.user_plate LIKE '%?'
                ORDER BY e.event_timestamp DESC
                LIMIT 50;
            """
            cur.execute(sql)
            rows = cur.fetchall()
            
            print(f"--- ÚLTIMAS 50 CORRECCIONES ENCONTRADAS ---")
            print(f"{'FECHA':<20} | {'ORIGINAL':<10} | {'CORREGIDA':<10}")
            print("-" * 46)
            
            for r in rows:
                print(f"{str(r['event_timestamp'])[:19]:<20} | {r['original']:<10} | {r['corrected']:<10}")
                
            print(f"\nTotal mostrados: {len(rows)}")

    except Exception as e:
        print(f"Error: {e}")
    finally:
        conn.close()

if __name__ == "__main__":
    check_fixes()
