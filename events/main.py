#!/usr/bin/env python3
# events_service.py
"""
Servicio de eventos: escucha notificaciones 'ocr_done' y procesa tracking → events.
Usa PostgreSQL LISTEN/NOTIFY para activación asíncrona.
"""
import os
import time
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()

DB_CONFIG = {
    'host': os.getenv('DB_HOST'),
    'port': os.getenv('DB_PORT'),
    'database': os.getenv('DB_NAME'),
    'user': os.getenv('DB_USER'),
    'password': os.getenv('DB_PASSWORD')
}

def safe_float(val):
    if val is None or val == '' or (isinstance(val, str) and val.lower() in ['nan', 'null']):
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None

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

    valid_centroids = [safe_float(r['centroid_x']) for r in records]
    valid_centroids = [x for x in valid_centroids if x is not None]
    if len(valid_centroids) < 2:
        return "IN"
    first_x, last_x = valid_centroids[0], valid_centroids[-1]
    return "OUT" if (last_x - first_x) > 0 else "IN"


def process_tracking_to_events(cursor):
    # 🔁 Ampliamos la consulta para incluir thumbnails
    select_query = """
    SELECT
        track_id,
        camera_id,
        count_autosinescalera,
        count_autoconescalera,
        conescalera_x_inicio,
        conescalera_x_fin,
        sinescalera_y_inicio,
        sinescalera_y_fin,
        img_autoconescalera,
        img_autosinescalera,
        img_patente,
        img_parabrisas,
        -- ✅ Thumbnails
        img_autoconescalera_thumb,
        img_autosinescalera_thumb,
        img_patente_thumb,
        img_parabrisas_thumb,
        patente_norm,
        patente_is_valid,
        last_seen
    FROM tracking
    WHERE
        track_id IS NOT NULL
        AND camera_id IS NOT NULL
        AND last_seen IS NOT NULL
        AND img_patente IS NOT NULL
        -- AND img_parabrisas IS NOT NULL  <-- QUITADO PARA QUE NO SEA OBLIGATORIO
        AND (
            (count_autoconescalera > count_autosinescalera AND
             conescalera_x_inicio IS NOT NULL AND
             conescalera_x_fin IS NOT NULL AND
             img_autoconescalera IS NOT NULL)
            OR
            (count_autoconescalera <= count_autosinescalera AND
             sinescalera_y_inicio IS NOT NULL AND
             sinescalera_y_fin IS NOT NULL AND
             img_autosinescalera IS NOT NULL)
        )
    """

    cursor.execute(select_query)
    rows = cursor.fetchall()

    if not rows:
        print("No hay nuevos registros para procesar.")
        return 0

    insert_query = """
    INSERT INTO events (
        track_id,
        camera_id,
        has_escalera,
        direccion,
        img_auto,
        img_patente,
        img_parabrisas,
        img_auto_thumb,        -- ✅ nuevo
        img_patente_thumb,     -- ✅ nuevo
        img_parabrisas_thumb,  -- ✅ nuevo
        patente_norm,
        patente_is_valid,
        event_timestamp
    ) VALUES (
        %(track_id)s,
        %(camera_id)s,
        %(has_escalera)s,
        %(direccion)s,
        %(img_auto)s,
        %(img_patente)s,
        %(img_parabrisas)s,
        %(img_auto_thumb)s,        -- ✅
        %(img_patente_thumb)s,     -- ✅
        %(img_parabrisas_thumb)s,  -- ✅
        %(patente_norm)s,
        %(patente_is_valid)s,
        %(event_timestamp)s
    )
    ON CONFLICT (track_id) DO NOTHING;
    """

    delete_objects_query = "DELETE FROM objects WHERE track_id = %s;"
    delete_tracking_query = "DELETE FROM tracking WHERE track_id = %s;"

    count = 0
    for row in rows:
        count_sin = row['count_autosinescalera'] or 0
        count_con = row['count_autoconescalera'] or 0
        has_escalera = count_con > count_sin
        direccion = get_direction_from_centroids(cursor, row['track_id'])

        # Seleccionar imágenes y thumbnails según escalera/no escalera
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
            'img_auto_thumb': img_auto_thumb,                 # ✅
            'img_patente_thumb': row['img_patente_thumb'],    # ✅
            'img_parabrisas_thumb': row['img_parabrisas_thumb'],  # ✅
            'patente_norm': row['patente_norm'],
            'patente_is_valid': row['patente_is_valid'],
            'event_timestamp': row['last_seen']
        }

        try:
            # Insertar en events
            cursor.execute(insert_query, event_data)

            # Si se insertó (rowcount > 0), eliminar datos intermedios
            if cursor.rowcount > 0:
                # Eliminar de tracking
                cursor.execute(delete_tracking_query, (row['track_id'],))
                # Eliminar de objects
                cursor.execute(delete_objects_query, (row['track_id'],))

                count += 1

        except Exception as e:
            # Si falla cualquier parte, se revierte toda la transacción
            raise e  # El error será capturado por el bloque try-except superior

    return count


def main():
    print("Iniciando Events Service — escuchando 'ocr_done'…")
    last_activity = time.time()

    while True:
        try:
            conn = psycopg2.connect(**DB_CONFIG)
            conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
            cursor = conn.cursor()

            # 👇 Iniciar escucha
            cursor.execute("LISTEN ocr_done;")
            print("✅ Escuchando notificaciones en canal 'ocr_done'…")

            # 🚀 PROCESAR BACKLOG INICIAL (por si hubo caídas)
            with conn.cursor(cursor_factory=RealDictCursor) as proc_cursor:
                count = process_tracking_to_events(proc_cursor)
                conn.commit()
                if count > 0:
                    print(f"✅ Backlog: Insertados {count} nuevos eventos.")

            while True:
                # Esperar notificación (timeout para mantener vivo)
                conn.poll()
                notifies = []
                while conn.notifies:
                    notifies.append(conn.notifies.pop(0))

                if notifies:
                    print(f"📩 Recibida(s) {len(notifies)} notificación(es). Procesando...")
                    try:
                        # Crear nuevo cursor transaccional para el procesamiento
                        with conn.cursor(cursor_factory=RealDictCursor) as proc_cursor:
                            count = process_tracking_to_events(proc_cursor)
                            conn.commit()
                            print(f"✅ Insertados {count} nuevos eventos.")
                    except Exception as e:
                        conn.rollback()
                        print(f"❌ Error al procesar eventos: {e}")

                # Pequeño timeout para evitar usar 100% CPU
                time.sleep(0.5)

                # Opcional: heartbeat cada 30s
                if time.time() - last_activity > 30:
                    print("💓 Heartbeat: events service activo.")
                    last_activity = time.time()

        except psycopg2.OperationalError as e:
            print("⚠️  Conexión perdida. Reintentando en 5s…", e)
            time.sleep(5)
        except KeyboardInterrupt:
            print("\n🛑 Detenido por usuario.")
            break
        except Exception as e:
            print("❌ Error inesperado:", e)
            time.sleep(5)
        finally:
            if 'conn' in locals() and conn and not conn.closed:
                conn.close()

if __name__ == "__main__":
    main()