import json
import logging
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from psycopg2.extras import RealDictCursor

from app.config import DAILY_REPORT_CONFIG_PATH, DB_CONFIG
from app.database import get_db_connection
from app.utils.media import process_image_for_display
# Importamos la nueva función de envío
from app.utils.email_sender import send_email_via_smtp

# Definir Zona Horaria
TZ_ARG = ZoneInfo("America/Argentina/Buenos_Aires")

DEFAULT_CONFIG = {
    "pending_report": { "enabled": False, "time": "18:00:00", "email": "", "last_run": "" },
    "full_report":    { "enabled": False, "time": "20:00:00", "email": "", "last_run": "" }
}

# --- GESTIÓN DE CONFIGURACIÓN ---
def load_daily_report_config():
    if not os.path.exists(DAILY_REPORT_CONFIG_PATH): return DEFAULT_CONFIG
    try:
        with open(DAILY_REPORT_CONFIG_PATH, 'r') as f:
            data = json.load(f)
            for key in DEFAULT_CONFIG:
                if key not in data: data[key] = DEFAULT_CONFIG[key]
            return data
    except: return DEFAULT_CONFIG

def save_daily_report_config(data):
    try:
        with open(DAILY_REPORT_CONFIG_PATH, 'w') as f: json.dump(data, f, indent=2)
    except Exception as e:
        logging.error(f"Error guardando config reporte: {e}")

# --- OBTENCIÓN DE DATOS ---
def get_activity_for_date(target_date_obj):
    conn = get_db_connection()
    pending, returned = [], []
    date_str = target_date_obj.strftime("%Y-%m-%d")
    
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            sql = """
            WITH LastEvents AS (
                SELECT DISTINCT ON (COALESCE(o.user_plate, e.patente_norm))
                    COALESCE(o.user_plate, e.patente_norm) as patente,
                    e.event_timestamp,
                    COALESCE(o.user_direction, e.direccion) as direccion,
                    COALESCE(o.user_has_escalera, e.has_escalera) as has_escalera,
                    e.img_auto_thumb, e.img_auto
                FROM events e
                LEFT JOIN events_user_override o ON e.event_id = o.event_id
                WHERE e.event_timestamp >= %s::date 
                  AND e.event_timestamp < (%s::date + INTERVAL '1 day')
                  AND COALESCE(o.user_plate, e.patente_norm) !~ '\\?'
                ORDER BY COALESCE(o.user_plate, e.patente_norm), e.event_timestamp DESC
            )
            SELECT * FROM LastEvents ORDER BY event_timestamp DESC;
            """
            cur.execute(sql, (date_str, date_str))
            rows = cur.fetchall()
            
            for r in rows:
                img_bytes = r['img_auto_thumb'] if r['img_auto_thumb'] else r['img_auto']
                img_b64 = process_image_for_display(img_bytes)
                ts = r['event_timestamp']
                time_str = ts.strftime("%H:%M:%S")
                item = { "patente": r['patente'], "hora": time_str, "escalera": "CON" if r['has_escalera'] else "SIN", "img_b64": img_b64 }
                if r['direccion'] == 'OUT': pending.append(item)
                else: returned.append(item)
    except Exception as e: logging.error(f"Error SQL reporte diario: {e}")
    finally: conn.close()
    return pending, returned

# --- GENERACIÓN DE HTML ---
def _build_html_table(items, title, color):
    if not items: return f"<p style='color:#777;font-size:12px;margin-top:15px;'>{title}: <b>0</b></p>", []
    rows = ""
    imgs = []
    for i, item in enumerate(items):
        cid = f"img_{title[:3]}_{i}".replace(" ", "")
        rows += f"<tr style='border-bottom:1px solid #eee;'><td style='padding:8px;'><b>{item['patente']}</b></td><td style='padding:8px;'>{item['hora']}</td><td style='padding:8px;'>{item['escalera']}</td><td style='padding:8px;text-align:right;'><img src='cid:{cid}' style='width:60px;border-radius:4px;'></td></tr>"
        if item['img_b64']: imgs.append((cid, item['img_b64']))
    
    html = f"""
    <div style="margin-top:15px; border:1px solid #ddd; border-radius:6px; overflow:hidden;">
        <div style="background:{color}; color:white; padding:8px; font-weight:bold; font-size:13px;">{title} ({len(items)})</div>
        <table style="width:100%; border-collapse:collapse; font-size:12px;">
            <tr style="background:#f9f9f9; text-align:left;"><th style="padding:6px;">Patente</th><th>Hora</th><th>Esc</th><th style="text-align:right;">Foto</th></tr>
            {rows}
        </table>
    </div>
    """
    return html, imgs

def _prepare_and_send(to_emails_str, subject, html_content_parts, images_list):
    """Prepara el cuerpo HTML final y llama al sender."""
    if not to_emails_str: return False, "Sin email configurado"
    recipients = [e.strip() for e in to_emails_str.replace(';', ',').split(',') if e.strip()]
    
    full_html = f"""
    <html><body style="font-family:sans-serif;padding:20px;background:#f4f4f5;">
        <div style="max-width:600px;margin:0 auto;background:white;padding:20px;border-radius:8px;">
            <h2 style="margin-top:0;color:#1e40af;">{subject}</h2>
            {''.join(html_content_parts)}
            <p style="font-size:11px;color:#999;margin-top:20px;text-align:center;">Escalera AI Monitor</p>
        </div>
    </body></html>
    """
    
    return send_email_via_smtp(recipients, subject, full_html, images_list)

# --- FUNCIONES PÚBLICAS (Llamadas por la API) ---

def send_report(report_type):
    config = load_daily_report_config()
    cfg = config.get(report_type, {})
    if not cfg.get("enabled"): return False, "Deshabilitado"
    
    now = datetime.now(TZ_ARG)
    pending, returned = get_activity_for_date(now)
    date_str = now.strftime("%d/%m/%Y")
    
    parts, imgs = [], []
    subj = ""
    
    if report_type == "pending_report":
        subj = f"⚠️ Reporte Pendientes - {date_str}"
        h, i = _build_html_table(pending, "No Regresaron", "#ef4444")
        parts.append(h); imgs.extend(i)
        if not pending: parts.append("<div style='padding:15px;text-align:center;'>✅ Sin pendientes. Todo regresó.</div>")
    else:
        subj = f"📊 Reporte Completo - {date_str}"
        h1, i1 = _build_html_table(pending, "Pendientes (Fuera)", "#ef4444")
        h2, i2 = _build_html_table(returned, "Finalizados (Regresaron)", "#10b981")
        parts.append(h1); imgs.extend(i1); parts.append(h2); imgs.extend(i2)

    return _prepare_and_send(cfg.get("email"), subj, parts, imgs)

def send_retro_email(date_str_iso, email_target):
    try:
        dt = datetime.strptime(date_str_iso, "%Y-%m-%d").replace(tzinfo=TZ_ARG)
        pending, returned = get_activity_for_date(dt)
        parts, imgs = [], []
        
        h1, i1 = _build_html_table(pending, "Quedaron Pendientes", "#ef4444")
        h2, i2 = _build_html_table(returned, "Finalizados en el día", "#10b981")
        
        parts.append(h1); imgs.extend(i1)
        parts.append(h2); imgs.extend(i2)
        
        if not pending and not returned:
            parts.append("<div style='padding:20px;text-align:center'>No hubo actividad registrada en esta fecha.</div>")

        subj = f"🗄️ Retroactivo {dt.strftime('%d/%m/%Y')}"
        return _prepare_and_send(email_target, subj, parts, imgs)
    except Exception as e: return False, str(e)