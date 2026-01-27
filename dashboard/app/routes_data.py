import base64
from fastapi import APIRouter, HTTPException, Body
from psycopg2.extras import RealDictCursor
from typing import Optional
from app.config import WHITELIST_PATH, SYSTEM_STATUS, SMTP_CONFIG
from app.database import get_db_connection
from app.utils import process_image_for_display
import os, shutil, re

router = APIRouter()
CLEAN_PATTERN = '%?%'

@router.get("/api/v2/tools/fix-candidates")
def get_fix_candidates():
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            sql = "SELECT e.event_id, e.event_timestamp, COALESCE(o.user_plate, e.patente_norm) as patente, e.img_patente_thumb, e.img_auto_thumb, e.img_patente, e.img_auto FROM events e LEFT JOIN events_user_override o ON e.event_id = o.event_id WHERE COALESCE(o.user_plate, e.patente_norm) LIKE %s ORDER BY e.event_timestamp DESC LIMIT 50"
            cur.execute(sql, (CLEAN_PATTERN,))
            results = []
            for r in cur.fetchall():
                p_img = base64.b64encode(r['img_patente_thumb']).decode('utf-8') if r['img_patente_thumb'] else process_image_for_display(r['img_patente'])
                a_img = base64.b64encode(r['img_auto_thumb']).decode('utf-8') if r['img_auto_thumb'] else process_image_for_display(r['img_auto'])
                results.append({ "id": r['event_id'], "ts": r['event_timestamp'].strftime("%d/%m %H:%M"), "patente": r['patente'], "img_patente": p_img, "img_auto": a_img })
            return results
    finally: conn.close()

@router.get("/api/v2/status-returns")
def get_status_returns(date_from: str, date_to: str, alert_type: Optional[str] = None, strict: bool = False):
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            clean_filter_lost = " AND COALESCE(o_in.user_plate, e_in.patente_norm) NOT LIKE %s "
            clean_filter_normal = " AND COALESCE(o.user_plate, e.patente_norm) NOT LIKE %s "
            if alert_type == "LOST":
                lc = "AND prev.direction = 'OUT' AND prev.has_escalera = TRUE" if strict else "AND prev.has_escalera = TRUE"
                sq = "" if strict else "AND (COALESCE(o2.user_direction, e2.direccion) = 'OUT')"
                sql = f"""SELECT e_in.event_id, prev.event_timestamp as hora_salida, e_in.event_timestamp as hora_entrada, COALESCE(o_in.user_plate, e_in.patente_norm) as patente, TRUE as esc_salida, FALSE as esc_regreso, 100 as historia_previa FROM events e_in LEFT JOIN events_user_override o_in ON e_in.event_id = o_in.event_id JOIN LATERAL (SELECT e2.event_timestamp, COALESCE(o2.user_direction, e2.direccion) as direction, COALESCE(o2.user_has_escalera, e2.has_escalera) as has_escalera FROM events e2 LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id WHERE COALESCE(o2.user_plate, e2.patente_norm) = COALESCE(o_in.user_plate, e_in.patente_norm) AND e2.event_timestamp < e_in.event_timestamp {sq} ORDER BY e2.event_timestamp DESC LIMIT 1) prev ON TRUE WHERE e_in.event_timestamp >= %s::date AND e_in.event_timestamp <= (%s::date + INTERVAL '1 day') AND COALESCE(o_in.user_direction, e_in.direccion) = 'IN' AND COALESCE(o_in.user_has_escalera, e_in.has_escalera) = FALSE {lc} {clean_filter_lost} ORDER BY e_in.event_timestamp DESC"""
                cur.execute(sql, [date_from, date_to, CLEAN_PATTERN])
            else:
                sql = f"""WITH Salidas AS (SELECT e.event_timestamp as hora, COALESCE(o.user_plate, e.patente_norm) as pat, COALESCE(o.user_has_escalera, e.has_escalera) as esc FROM events e LEFT JOIN events_user_override o ON e.event_id = o.event_id LEFT JOIN events_deleted d ON e.event_id = d.event_id WHERE d.event_id IS NULL AND COALESCE(o.user_direction, e.direccion) = 'OUT' AND COALESCE(o.user_plate, e.patente_norm) IS NOT NULL {clean_filter_normal} AND e.event_timestamp >= %s::date AND e.event_timestamp <= (%s::date + INTERVAL '1 day')) SELECT s.pat, s.hora, s.esc, (SELECT min(e2.event_timestamp) FROM events e2 LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id WHERE COALESCE(o2.user_plate, e2.patente_norm) = s.pat AND e2.event_timestamp > s.hora) as prox, (SELECT COALESCE(o3.user_has_escalera, e3.has_escalera) FROM events e3 LEFT JOIN events_user_override o3 ON e3.event_id = o3.event_id WHERE COALESCE(o3.user_plate, e3.patente_norm) = s.pat AND e3.event_timestamp > s.hora ORDER BY e3.event_timestamp ASC LIMIT 1) as esc_reg, (SELECT count(*) FROM events e4 LEFT JOIN events_user_override o4 ON e4.event_id = o4.event_id WHERE COALESCE(o4.user_plate, e4.patente_norm) = s.pat AND e4.event_timestamp < s.hora) as hist FROM Salidas s ORDER BY s.hora DESC"""
                cur.execute(sql, [CLEAN_PATTERN, date_from, date_to])
            res = []
            for r in cur.fetchall():
                st, msg, alert = "PENDIENTE", "NO HA REGRESADO", False
                salida_dt = r.get('hora') or r.get('hora_salida')
                patente = r.get('pat') or r.get('patente')
                sal_con = r.get('esc') if 'esc' in r else (r.get('esc_salida') is True)
                if alert_type == "LOST": 
                    st, msg, alert = "ALERTA", f"⚠️ ALERTA: Volvió SIN ({(r.get('hora_entrada') or salida_dt).strftime('%d/%m %H:%M')})", True
                elif r.get('prox'):
                    st, msg = "RESUELTO", f"Regresó: {r['prox'].strftime('%d/%m %H:%M')}"
                    if sal_con and r['esc_reg'] is False: alert, msg = True, f"⚠️ ALERTA: Volvió SIN ({r['prox'].strftime('%d/%m %H:%M')})"
                res.append({ "patente": patente, "salida_dt": salida_dt.isoformat() if salida_dt else None, "salida": salida_dt.strftime("%d/%m %H:%M") if salida_dt else "--", "estado": st, "mensaje": msg, "es_alerta": alert, "tiene_historia": (r.get('hist', r.get('historia_previa', 0)) > 0) })
            return {"data": sorted(res, key=lambda x: (not x['es_alerta'], x['salida_dt']), reverse=True)}
    finally: conn.close()

@router.get("/api/v2/config/whitelist")
def get_whitelist():
    if not os.path.exists(WHITELIST_PATH): return {"items": []}
    with open(WHITELIST_PATH, "r") as f: return {"items": sorted(list(set([l.strip().upper() for l in f if l.strip()])))}

@router.post("/api/v2/config/whitelist")
def add_whitelist(plate: str = Body(..., embed=True)):
    p = re.sub(r"[^A-Z0-9]", "", plate.upper().strip())
    if len(p) < 6: raise HTTPException(400, "Patente corta")
    curr = []
    if os.path.exists(WHITELIST_PATH):
        with open(WHITELIST_PATH, "r") as f: curr = [l.strip().upper() for l in f if l.strip()]
    if p in curr: return {"ok": True, "msg": "Existe"}
    curr.append(p); curr.sort()
    try: shutil.copy2(WHITELIST_PATH, WHITELIST_PATH + ".bak")
    except: pass
    with open(WHITELIST_PATH, "w") as f: f.write("\n".join(curr) + "\n")
    return {"ok": True, "added": p}

@router.delete("/api/v2/config/whitelist/{plate}")
def del_whitelist(plate: str):
    p = plate.upper().strip()
    if not os.path.exists(WHITELIST_PATH): return {"ok": False}
    with open(WHITELIST_PATH, "r") as f: lines = [l.strip().upper() for l in f if l.strip()]
    if p not in lines: return {"ok": False}
    lines.remove(p)
    with open(WHITELIST_PATH, "w") as f: f.write("\n".join(lines) + "\n")
    return {"ok": True}

@router.get("/api/v2/config/blacklist")
def get_blacklist():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            wl = set()
            if os.path.exists(WHITELIST_PATH):
                with open(WHITELIST_PATH, "r") as f: wl = set([l.strip().upper() for l in f if l.strip()])
            cur.execute("SELECT DISTINCT COALESCE(o.user_plate, e.patente_norm) as plate FROM events e LEFT JOIN events_user_override o ON e.event_id = o.event_id WHERE e.event_timestamp >= (NOW() - INTERVAL '7 DAYS') AND LENGTH(COALESCE(o.user_plate, e.patente_norm)) >= 6 AND COALESCE(o.user_plate, e.patente_norm) NOT LIKE %s", (CLEAN_PATTERN,))
            cand = [r[0].upper() for r in cur.fetchall() if r[0].upper() not in wl]
            return {"items": sorted(cand)}
    finally: conn.close()