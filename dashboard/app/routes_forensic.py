import os, io, threading, base64
from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from psycopg2.extras import RealDictCursor
from app.config import TEMPLATES_DIR, templates, EVIDENCE_DIR
from app.database import get_db_connection
from app.utils import download_forensic_clip

router = APIRouter()

@router.get("/", response_class=HTMLResponse)
async def index_v2(request: Request):
    # CAMBIO AQUI: Obtenemos el usuario y lo pasamos al contexto
    user = request.session.get("user")
    return templates.TemplateResponse("monitor.html", {"request": request, "user": user})

@router.get("/forence", response_class=HTMLResponse)
def forence_view(id: int = Query(...)):
    with open(os.path.join(TEMPLATES_DIR, "forence.html"), "r") as f: return HTMLResponse(f.read().replace("{{EVENT_ID}}", str(id)))

@router.get("/api/forence/data/{event_id}")
def get_forensic_data(event_id: int):
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT event_timestamp, patente_norm, img_patente_thumb FROM events WHERE event_id = %s", (event_id,))
            ein = cur.fetchone()
            if not ein: return JSONResponse(404, {"error": "No encontrado"})
            cur.execute("SELECT event_timestamp, img_patente_thumb FROM events e LEFT JOIN events_user_override o ON e.event_id = o.event_id WHERE COALESCE(o.user_plate, e.patente_norm) = %s AND e.event_timestamp < %s AND COALESCE(o.user_direction, e.direccion) = 'OUT' AND COALESCE(o.user_has_escalera, e.has_escalera) = TRUE ORDER BY e.event_timestamp DESC LIMIT 1", (ein['patente_norm'], ein['event_timestamp']))
            eout = cur.fetchone()
            if not eout: return JSONResponse(404, {"error": "Sin salida"})
            
            if not os.path.exists(os.path.join(EVIDENCE_DIR, f"evidence_{event_id}_IN.mp4")):
                threading.Thread(target=lambda: (download_forensic_clip(16, eout['event_timestamp'], event_id, "OUT"), download_forensic_clip(16, ein['event_timestamp'], event_id, "IN"))).start()
            
            return {
                "patente": ein['patente_norm'], "ts_in": ein['event_timestamp'].strftime("%d/%m %H:%M"), "ts_out": eout['event_timestamp'].strftime("%d/%m %H:%M"),
                "video_in": f"/static/evidence/evidence_{event_id}_IN.mp4", "video_out": f"/static/evidence/evidence_{event_id}_OUT.mp4",
                "img_in": base64.b64encode(ein['img_patente_thumb'] or b'').decode('utf-8'), "img_out": base64.b64encode(eout['img_patente_thumb'] or b'').decode('utf-8')
            }
    finally: conn.close()

@router.get("/api/v2/event/{event_id}/full-image/{img_type}")
def get_full_image(event_id: int, img_type: str):
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            # CORRECCIÓN AQUÍ: Si img_type contiene "patente", seleccionamos img_patente
            col_name = 'img_patente' if 'patente' in img_type else 'img_auto'
            cur.execute(f"SELECT {col_name} FROM events WHERE event_id = %s", (event_id,))
            row = cur.fetchone()
            if row and row[0]: return StreamingResponse(io.BytesIO(bytes(row[0])), media_type="image/jpeg")
            return JSONResponse(404, {"error": "No img"})
    except Exception as e:
        return JSONResponse(500, {"error": str(e)})
    finally:
        if 'conn' in locals(): conn.close()