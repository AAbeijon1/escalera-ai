import os, glob, logging
from app.config import EVIDENCE_DIR
from app.database import get_db_connection

def cleanup_orphan_evidence():
    deleted_count = 0
    errors = []
    valid_event_ids = set()
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            # Query IDs de alertas LOST estrictas validas
            cur.execute("""
            SELECT e_in.event_id FROM events e_in
            LEFT JOIN events_user_override o_in ON e_in.event_id = o_in.event_id
            JOIN LATERAL (
                SELECT COALESCE(o2.user_direction, e2.direccion) as direction, 
                       COALESCE(o2.user_has_escalera, e2.has_escalera) as has_escalera
                FROM events e2 LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id
                WHERE COALESCE(o2.user_plate, e2.patente_norm) = COALESCE(o_in.user_plate, e_in.patente_norm)
                  AND e2.event_timestamp < e_in.event_timestamp
                ORDER BY e2.event_timestamp DESC LIMIT 1
            ) prev ON TRUE
            WHERE COALESCE(o_in.user_direction, e_in.direccion) = 'IN'
              AND COALESCE(o_in.user_has_escalera, e_in.has_escalera) = FALSE
              AND prev.direction = 'OUT' AND prev.has_escalera = TRUE
            """)
            valid_event_ids = {r[0] for r in cur.fetchall()}
    except Exception as e:
        return 0, [str(e)]
    finally: conn.close()

    files = glob.glob(os.path.join(EVIDENCE_DIR, "evidence_*.mp4"))
    for file_path in files:
        filename = os.path.basename(file_path)
        try:
            parts = filename.split('_')
            if len(parts) >= 2 and parts[1].isdigit():
                if int(parts[1]) not in valid_event_ids:
                    os.remove(file_path)
                    deleted_count += 1
        except Exception as e: errors.append(f"Error borrando {filename}: {str(e)}")

    return deleted_count, errors