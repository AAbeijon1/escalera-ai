import base64, io
from typing import Optional
from datetime import datetime
from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from psycopg2.extras import RealDictCursor
from app.database import get_db_connection
from app.utils import process_image_for_display, generate_feed_pdf, generate_history_pdf 

router = APIRouter()

# --- FILTRO GLOBAL PARA LIMPIEZA (REGEX) ---
SQL_CLEAN_FILTER = " AND COALESCE(o.user_plate, e.patente_norm) !~ '\\?' "

def bytes_to_b64(data):
    if not data: return None
    return base64.b64encode(data).decode('utf-8')

@router.get("/api/kpis")
def get_kpis(
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    camera_id: Optional[int] = Query(None),
    direccion: Optional[str] = Query(None),
    estado: Optional[str] = Query(None),
    search_placa: Optional[str] = Query(None),
    wl_filter: Optional[str] = Query(None),
    alert_type: Optional[str] = Query(None),
):
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            where = ["1=1"]
            params = []
            
            # Filter removed to show all plates including those with '?'
            # where.append("COALESCE(o.user_plate, e.patente_norm) !~ '\\?'")

            if date_from:
                where.append("e.event_timestamp >= %s::timestamp")
                params.append(date_from)
            if date_to:
                where.append("e.event_timestamp <= %s::timestamp")
                params.append(date_to)
            if camera_id:
                where.append("e.camera_id = %s")
                params.append(camera_id)
            if search_placa:
                where.append("COALESCE(o.user_plate, e.patente_norm) ILIKE %s")
                params.append(f"%{search_placa.strip()}%")
            
            if direccion:
                target = "IN" if direccion == "Entra" else "OUT"
                where.append("COALESCE(o.user_direction, e.direccion) = %s")
                params.append(target)
            if estado in ["CON", "SIN"]:
                target = True if estado == "CON" else False
                where.append("COALESCE(o.user_has_escalera, e.has_escalera) = %s")
                params.append(target)

            sql = f"""
            SELECT 
                COUNT(*) as total,
                SUM(CASE WHEN COALESCE(o.user_has_escalera, e.has_escalera) IS TRUE THEN 1 ELSE 0 END) as count_con,
                SUM(CASE WHEN COALESCE(o.user_has_escalera, e.has_escalera) IS FALSE THEN 1 ELSE 0 END) as count_sin,
                SUM(CASE WHEN COALESCE(o.user_direction, e.direccion) = 'IN' AND COALESCE(o.user_has_escalera, e.has_escalera) IS TRUE THEN 1 ELSE 0 END) as in_con,
                SUM(CASE WHEN COALESCE(o.user_direction, e.direccion) = 'IN' AND COALESCE(o.user_has_escalera, e.has_escalera) IS FALSE THEN 1 ELSE 0 END) as in_sin,
                SUM(CASE WHEN COALESCE(o.user_direction, e.direccion) = 'OUT' AND COALESCE(o.user_has_escalera, e.has_escalera) IS TRUE THEN 1 ELSE 0 END) as out_con,
                SUM(CASE WHEN COALESCE(o.user_direction, e.direccion) = 'OUT' AND COALESCE(o.user_has_escalera, e.has_escalera) IS FALSE THEN 1 ELSE 0 END) as out_sin,
                SUM(CASE WHEN o.user_auth IS TRUE OR (o.user_auth IS NULL AND e.patente_is_valid) THEN 1 ELSE 0 END) as wl_hits
            FROM events e
            LEFT JOIN events_user_override o ON e.event_id = o.event_id
            WHERE {' AND '.join(where)}
            """
            cur.execute(sql, params)
            r = cur.fetchone()
            
            diff = (r['in_con'] or 0) - (r['out_con'] or 0)
            
            return {
                "total_eventos": r['total'],
                "ocr_count": r['total'], 
                "wl_hits": r['wl_hits'],
                "diferencia_escaleras": diff,
                "by_dir_estado": {
                    "Entra": {"CON": r['in_con'], "SIN": r['in_sin']},
                    "Sale": {"CON": r['out_con'], "SIN": r['out_sin']}
                },
                "estado": {"CON": r['count_con'], "SIN": r['count_sin'], "UNKNOWN": 0}
            }
    finally: conn.close()

@router.get("/api/v2/events")
def get_events_paginated(date_from: str = Query(...), date_to: str = Query(...), page: int = 1, limit: int = 20, alert_type: Optional[str] = None, strict: bool = False, search_placa: Optional[str] = None):
    conn = get_db_connection()
    offset = (page - 1) * limit
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # RE-ESCRITURA LOGICA PARAMETROS
            where = ["d.event_id IS NULL"]
            params = []

            # SMART LOGIC FECHAS
            # Asumimos formato ISO strings que vienen del frontend
            try:
                dt_from = datetime.fromisoformat(date_from)
                dt_to = datetime.fromisoformat(date_to)
                
                if abs((dt_to - dt_from).total_seconds()) < 60:
                     # Rango casi nulo: asumimos que quiere TODO el día si es medianoche, 
                     # o desde esa hora en adelante. 
                     # Para mantener compatibilidad con "filtro hoy", si es medianoche -> todo el dia.
                     if dt_from.hour == 0 and dt_from.minute == 0:
                         where.append("e.event_timestamp >= %s::timestamp")
                         where.append("e.event_timestamp < (%s::timestamp + INTERVAL '1 day')")
                         params.append(date_from)
                         params.append(date_from)
                     else:
                         # Si puso una hora específica (ej 10:30 a 10:30), mostramos esa hora en adelante?
                         # O simplemente exacto. Usemos exacto.
                         where.append("e.event_timestamp >= %s::timestamp")
                         where.append("e.event_timestamp <= %s::timestamp")
                         params.append(date_from)
                         params.append(date_to)
                else:
                    where.append("e.event_timestamp >= %s::timestamp")
                    where.append("e.event_timestamp <= %s::timestamp")
                    params.append(date_from)
                    params.append(date_to)
            except ValueError:
                # Fallback por si no parsea
                where.append("e.event_timestamp >= %s::timestamp")
                where.append("e.event_timestamp <= %s::timestamp")
                params.append(date_from)
                params.append(date_to)

            # Filter removed to show all plates including those with '?'
            # where.append("COALESCE(o.user_plate, e.patente_norm) !~ '\\?'")
            
            if search_placa and search_placa.strip():
                where.append("COALESCE(o.user_plate, e.patente_norm) ILIKE %s")
                params.append(f"%{search_placa.strip()}%")

            if alert_type == "LOST":
                logic = "(SELECT CASE WHEN prev.dir = 'OUT' AND prev.esc = TRUE THEN 1 ELSE 0 END FROM (SELECT COALESCE(o2.user_direction, e2.direccion) as dir, COALESCE(o2.user_has_escalera, e2.has_escalera) as esc FROM events e2 LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id WHERE COALESCE(o2.user_plate, e2.patente_norm) = COALESCE(o.user_plate, e.patente_norm) AND e2.event_timestamp < e.event_timestamp ORDER BY e2.event_timestamp DESC LIMIT 1) prev) = 1" if strict else "COALESCE(o.user_plate, e.patente_norm) IN (SELECT DISTINCT COALESCE(o2.user_plate, e2.patente_norm) FROM events e2 LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id WHERE (COALESCE(o2.user_direction, e2.direccion) = 'OUT') AND (COALESCE(o2.user_has_escalera, e2.has_escalera) = TRUE) AND e2.event_timestamp < e.event_timestamp AND e2.event_timestamp >= (%s::date - INTERVAL '30 days'))"
                if not strict: params.append(date_from)
                where.append(f"(COALESCE(o.user_direction, e.direccion) = 'IN') AND (COALESCE(o.user_has_escalera, e.has_escalera) = FALSE) AND {logic}")

            # CALCULAR TOTAL (COUNT)
            count_sql = f"SELECT COUNT(*) FROM events e LEFT JOIN events_user_override o ON e.event_id = o.event_id LEFT JOIN events_deleted d ON e.event_id = d.event_id WHERE {' AND '.join(where)}"
            cur.execute(count_sql, params)
            total_count = cur.fetchone()['count']

            sql = f"""
            WITH Deduped AS (SELECT e.event_timestamp, e.event_id, e.camera_id, COALESCE(o.user_direction, e.direccion) as dir, COALESCE(o.user_plate, e.patente_norm) as pat, COALESCE(o.user_has_escalera, e.has_escalera) as esc, o.user_auth, e.img_patente_thumb, e.img_auto_thumb, e.img_patente, e.img_auto, ROW_NUMBER() OVER(PARTITION BY COALESCE(o.user_plate, e.patente_norm), date_trunc('second', e.event_timestamp) ORDER BY e.event_id DESC) as rn FROM events e LEFT JOIN events_user_override o ON e.event_id = o.event_id LEFT JOIN events_deleted d ON e.event_id = d.event_id WHERE {' AND '.join(where)})
            SELECT * FROM Deduped WHERE rn = 1 ORDER BY event_timestamp DESC LIMIT %s OFFSET %s
            """
            cur.execute(sql, params + [limit, offset])
            events = []
            for r in cur.fetchall():
                is_auth = r['user_auth']
                if is_auth is None and r['pat']:
                    cur.execute("SELECT 1 FROM whitelist WHERE plate = %s", (r['pat'],))
                    if cur.fetchone(): is_auth = True
                
                # --- CORRECCIÓN AQUÍ ---
                # Convertimos bytes a Base64 para que sean serializables
                img_patente_b64 = bytes_to_b64(r['img_patente'])
                img_auto_b64 = bytes_to_b64(r['img_auto'])
                
                # Si hay thumbnail, usamos thumbnail. Si no, usamos la imagen completa convertida a Base64.
                # Nota: En el frontend, `img_patente` se usa como fallback si `plate_url_thumb` es nulo.
                # Pero si devolvemos el base64 aquí, el frontend lo usará correctamente.
                
                events.append({
                    "id": r['event_id'], "fecha_hora": r['event_timestamp'].strftime("%d/%m %H:%M"), "patente": r['pat'] or "---", "autorizado": is_auth,
                    "direccion": "Entra" if r['dir'] == 'IN' else "Sale", "escalera": "CON" if r['esc'] else "SIN", "camara_id": r['camera_id'],
                    "plate_pid": r['event_id'], "plate_text": r['pat'], "has_escalera": r['esc'], "user_direction": r['dir'],
                    "plate_url_thumb": f"data:image/jpeg;base64,{base64.b64encode(r['img_patente_thumb']).decode('utf-8')}" if r['img_patente_thumb'] else None,
                    "frame_url_thumb": f"data:image/jpeg;base64,{base64.b64encode(r['img_auto_thumb']).decode('utf-8')}" if r['img_auto_thumb'] else None,
                    
                    # Estos campos ahora contienen strings base64 válidos (o None)
                    "img_patente": img_patente_b64, 
                    "img_auto": img_auto_b64 
                })
            return {"items": events, "next_page": page + 1 if len(events) == limit else None, "total_count": total_count}
    finally: conn.close()

@router.get("/api/v2/history/{patente}")
def get_vehicle_history(patente: str):
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT e.event_id, e.event_timestamp, COALESCE(o.user_direction, e.direccion) as dir, COALESCE(o.user_has_escalera, e.has_escalera) as esc, e.img_patente_thumb, e.img_auto_thumb, e.img_patente, e.img_auto FROM events e LEFT JOIN events_user_override o ON e.event_id = o.event_id LEFT JOIN events_deleted d ON e.event_id = d.event_id WHERE d.event_id IS NULL AND COALESCE(o.user_plate, e.patente_norm) = %s ORDER BY e.event_timestamp ASC", (patente,))
            rows = cur.fetchall()
            trips, pending = [], None
            for r in rows:
                img_p = bytes_to_b64(r['img_patente_thumb']) if r['img_patente_thumb'] else process_image_for_display(r['img_patente'])
                img_a = bytes_to_b64(r['img_auto_thumb']) if r['img_auto_thumb'] else process_image_for_display(r['img_auto'])
                
                evt = {"id": r['event_id'], "patente": img_p, "auto": img_a, "hora": r['event_timestamp'].strftime("%d/%m %H:%M"), "label": "SALIDA →" if r['dir'] == 'OUT' else "← ENTRADA", "escalera": "CON" if r['esc'] else "SIN", "esc_bool": r['esc']}
                
                if r['dir'] == 'OUT':
                    if pending: trips.append({"salida": pending, "entrada": {"tipo": "GHOST", "label": "ENTRADA SF", "hora": "---"}, "estado": "COMPLETADO"})
                    pending = evt
                elif r['dir'] == 'IN':
                    if pending:
                        st = "COMPLETADO"
                        if pending['esc_bool'] and not evt['esc_bool']: st = "⚠️ PERDIÓ ESCALERA"
                        elif not pending['esc_bool'] and evt['esc_bool']: st = "⚠️ GANÓ ESCALERA"
                        trips.append({"salida": pending, "entrada": evt, "estado": st})
                        pending = None
                    else: 
                        trips.append({"salida": {"tipo": "GHOST", "label": "SALIDA SF", "hora": "---"}, "entrada": evt, "estado": "COMPLETADO"})
            
            if pending: trips.append({"salida": pending, "entrada": None, "estado": "NO HA REGRESADO"})
            return {"trips": trips[::-1], "patente": patente}
    finally: conn.close()

@router.get("/api/v2/plates/suggest")
def suggest_plates(q: str = Query(..., min_length=1)):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT COALESCE(o.user_plate, e.patente_norm) as plate FROM events e LEFT JOIN events_user_override o ON e.event_id = o.event_id WHERE COALESCE(o.user_plate, e.patente_norm) ILIKE %s ORDER BY plate LIMIT 10", (f"%{q}%",))
            return [r[0] for r in cur.fetchall() if r[0]]
    finally: conn.close()

@router.get("/api/v2/report/current_view")
def download_current_view_report(
    date_from: str = Query(...), 
    date_to: str = Query(...), 
    alert_type: Optional[str] = None, 
    strict: bool = False, 
    search_placa: Optional[str] = None
):
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            where = ["d.event_id IS NULL", "e.event_timestamp >= %s::timestamp", "e.event_timestamp <= %s::timestamp"]
            params = [date_from, date_to]
            
            # Filter removed to show all plates including those with '?'
            # where.append("COALESCE(o.user_plate, e.patente_norm) !~ '\\?'")
            
            if search_placa and search_placa.strip():
                where.append("COALESCE(o.user_plate, e.patente_norm) ILIKE %s")
                params.append(f"%{search_placa.strip()}%")

            if alert_type == "LOST":
                logic = "(SELECT CASE WHEN prev.dir = 'OUT' AND prev.esc = TRUE THEN 1 ELSE 0 END FROM (SELECT COALESCE(o2.user_direction, e2.direccion) as dir, COALESCE(o2.user_has_escalera, e2.has_escalera) as esc FROM events e2 LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id WHERE COALESCE(o2.user_plate, e2.patente_norm) = COALESCE(o.user_plate, e.patente_norm) AND e2.event_timestamp < e.event_timestamp ORDER BY e2.event_timestamp DESC LIMIT 1) prev) = 1" if strict else "COALESCE(o.user_plate, e.patente_norm) IN (SELECT DISTINCT COALESCE(o2.user_plate, e2.patente_norm) FROM events e2 LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id WHERE (COALESCE(o2.user_direction, e2.direccion) = 'OUT') AND (COALESCE(o2.user_has_escalera, e2.has_escalera) = TRUE) AND e2.event_timestamp < e.event_timestamp AND e2.event_timestamp >= (%s::date - INTERVAL '30 days'))"
                if not strict: params.append(date_from)
                where.append(f"(COALESCE(o.user_direction, e.direccion) = 'IN') AND (COALESCE(o.user_has_escalera, e.has_escalera) = FALSE) AND {logic}")

            sql = f"""
            SELECT e.event_timestamp, e.camera_id, COALESCE(o.user_direction, e.direccion) as dir, 
                   COALESCE(o.user_plate, e.patente_norm) as pat, COALESCE(o.user_has_escalera, e.has_escalera) as esc
            FROM events e 
            LEFT JOIN events_user_override o ON e.event_id = o.event_id 
            LEFT JOIN events_deleted d ON e.event_id = d.event_id 
            WHERE {' AND '.join(where)}
            ORDER BY e.event_timestamp DESC
            """
            cur.execute(sql, params)
            rows = cur.fetchall()

            data = []
            for r in rows:
                data.append({
                    "fecha_hora": r['event_timestamp'].strftime("%d/%m %H:%M"),
                    "patente": r['pat'] or "---",
                    "camara_id": r['camera_id'],
                    "direccion": "Entra" if r['dir'] == 'IN' else "Sale",
                    "escalera": "CON" if r['esc'] else "SIN"
                })

            desc = f"Desde {date_from} hasta {date_to}"
            if search_placa: desc += f" | Placa: {search_placa}"
            if alert_type: desc += f" | Filtro: {alert_type}"
            
            pdf_file = generate_feed_pdf(data, desc)
            return StreamingResponse(pdf_file, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename=reporte_escalera_{date_from}.pdf"})
    finally: conn.close()