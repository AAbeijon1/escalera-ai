
import os
import psycopg2
from psycopg2.extras import RealDictCursor
import sys
from dotenv import load_dotenv

load_dotenv()

DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'database': os.getenv('DB_NAME', 'escalera'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', '')
}

def get_direction_from_centroids(cursor, track_id):
    cursor.execute("""
        SELECT centroid_x
        FROM objects
        WHERE track_id = %s AND centroid_x IS NOT NULL
        ORDER BY frame ASC
    """, (track_id,))
    records = cursor.fetchall()
    if not records:
        return "IN"
    valid_centroids = [float(r['centroid_x']) for r in records if r['centroid_x'] is not None]
    if len(valid_centroids) < 2:
        return "IN"
    first_x, last_x = valid_centroids[0], valid_centroids[-1]
    return "OUT" if (last_x - first_x) > 0 else "IN"

def process_one(track_id):
    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            print(f"Fetching track {track_id} from tracking...")
            cur.execute("SELECT * FROM tracking WHERE track_id = %s", (track_id,))
            row = cur.fetchone()
            if not row:
                print("Track not found in tracking table.")
                return

            has_escalera = (row['count_autoconescalera'] or 0) > (row['count_autosinescalera'] or 0)
            direccion = get_direction_from_centroids(cur, track_id)
            print(f"Direction found: {direccion}")

            img_auto = row['img_autoconescalera'] if has_escalera else row['img_autosinescalera']
            img_auto_thumb = row['img_autoconescalera_thumb'] if has_escalera else row['img_autosinescalera_thumb']

            event_data = {
                'track_id': row['track_id'],
                'camera_id': row['camera_id'],
                'has_escalera': has_escalera,
                'direccion': direccion,
                'img_auto': img_auto,
                'img_patente': row['img_patente'],
                'img_parabrisas': row['img_parabrisas'],
                'img_auto_thumb': img_auto_thumb,
                'img_patente_thumb': row['img_patente_thumb'],
                'img_parabrisas_thumb': row['img_parabrisas_thumb'],
                'patente_norm': row['patente_norm'],
                'patente_is_valid': row['patente_is_valid'],
                'event_timestamp': row['last_seen']
            }

            print("Attempting insert into events...")
            insert_query = """
            INSERT INTO events (
                track_id, camera_id, has_escalera, direccion,
                img_auto, img_patente, img_parabrisas,
                img_auto_thumb, img_patente_thumb, img_parabrisas_thumb,
                patente_norm, patente_is_valid, event_timestamp
            ) VALUES (
                %(track_id)s, %(camera_id)s, %(has_escalera)s, %(direccion)s,
                %(img_auto)s, %(img_patente)s, %(img_parabrisas)s,
                %(img_auto_thumb)s, %(img_patente_thumb)s, %(img_parabrisas_thumb)s,
                %(patente_norm)s, %(patente_is_valid)s, %(event_timestamp)s
            ) ON CONFLICT (track_id) DO NOTHING;
            """
            cur.execute(insert_query, event_data)
            print(f"Rows affected: {cur.rowcount}")

            if cur.rowcount > 0:
                print("Deleting from tracking and objects...")
                # We'll skip actual deletion for safety during debug unless it worked
                # conn.commit()
                print("COMMITTED (simulation: uncomment to real commit)")
                conn.commit() 
            else:
                print("Insert did nothing (conflict or fail).")
                conn.rollback()

    except Exception as e:
        print(f"FAILED: {e}")
        conn.rollback()
    finally:
        conn.close()

if __name__ == "__main__":
    process_one(1174131)
