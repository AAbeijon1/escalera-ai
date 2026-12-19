import logging, smtplib, base64, json
import numpy as np
import cv2
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import JSONResponse
from psycopg2.extras import RealDictCursor
import time

from app.database import get_db_connection
from app.config import SMTP_CONFIG, NVR_USER, NVR_PASS, NVR_IP, NVR_PORT, logger, NIGHT_DETECTION_CONFIG_PATH
from app.utils import audit_image_analysis, cleanup_orphan_evidence, audit_glm4_analysis, save_for_retraining
from app.routes_data import get_status_returns
from app.utils.email_sender import send_email_via_smtp
from fastapi import BackgroundTasks
import os, threading, io
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from datetime import datetime, timedelta

router = APIRouter()

# --- TASK STORE PARA AUDITORÍA NOCTURNA ---
night_audit_tasks = {}

def send_correction_email(to, pat, img_bytes, result_type, reason, bg_color, title_color, event_date):
    try:
        nparr = np.frombuffer(img_bytes, np.uint8)
        img_cv = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        ret, buf = cv2.imencode('.jpg', img_cv)
        
        msg = MIMEMultipart('related')
        msg['From'] = f"Escalera AI Limpieza <{SMTP_CONFIG['user']}>"
        msg['To'] = to
        msg['Subject'] = f"🔧 CORRECCIÓN: {pat} ({event_date}) -> {result_type}"
        
        html = f"""<html><body style="font-family:Arial;padding:20px;background:{bg_color};"><div style="max-width:600px;margin:0 auto;background:white;border-radius:8px;padding:20px;border:1px solid #ddd;"><h2 style="color:{title_color};margin-top:0;">Corrección IA</h2><p>Vehículo: <strong>{pat}</strong></p><p>Fecha Evento: <strong>{event_date}</strong></p><p>Nuevo Estado: <strong>{result_type}</strong></p><div style="background:#f3f4f6;padding:10px;"><strong>Motivo:</strong> {reason}</div><div style="text-align:center;"><img src="cid:evidence_fix" style="width:100%;"></div></div></body></html>"""
        
        msg.attach(MIMEText(html, 'html'))
        att = MIMEImage(buf.tobytes())
        att.add_header('Content-ID', '<evidence_fix>')
        msg.attach(att)
        
        # --- LÓGICA SSL/TLS ---
        if SMTP_CONFIG['port'] == 465:
            s = smtplib.SMTP_SSL(SMTP_CONFIG['server'], SMTP_CONFIG['port'])
        else:
            s = smtplib.SMTP(SMTP_CONFIG['server'], SMTP_CONFIG['port'])
            s.starttls()
        # ----------------------

        s.login(SMTP_CONFIG['user'], SMTP_CONFIG['password'])
        s.sendmail(SMTP_CONFIG['user'], [to], msg.as_string())
        s.quit()
    except Exception as ex: logging.error(f"Error mail: {ex}")
def send_external_audit_email(to, pat, img_bytes, current_val, suggested_val, reason, event_date):
    try:
        msg = MIMEMultipart('related')
        msg['From'] = f"Escalera AI Auditor <{SMTP_CONFIG['user']}>"
        msg['To'] = to
        msg['Subject'] = f"🔍 AUDITORÍA EXTERNA: {pat} ({event_date})"
        
        bg_color = "#fef9c3" # Amarillo clarito para auditoría
        title_color = "#a16207"
        
        c_str = "CON ESCALERA" if current_val else "SIN ESCALERA"
        s_str = "CON ESCALERA" if suggested_val else "SIN ESCALERA"

        html = f"""
        <html><body style="font-family:Arial;padding:20px;background:{bg_color};">
            <div style="max-width:600px;margin:0 auto;background:white;border-radius:8px;padding:20px;border:1px solid #ddd;">
                <h2 style="color:{title_color};margin-top:0;">Hallazgo Auditoría Externa (GLM-4)</h2>
                <p>Vehículo: <strong>{pat}</strong></p>
                <p>Fecha Evento: <strong>{event_date}</strong></p>
                <hr>
                <p>Valor Actual: <span style="color:#666;">{c_str}</span></p>
                <p>Sugerencia GLM-4: <strong style="color:#d97706;">{s_str}</strong></p>
                <div style="background:#f3f4f6;padding:15px;border-radius:5px;margin:15px 0;">
                    <strong>Motivo Sugerencia:</strong><br>{reason}
                </div>
                <div style="text-align:center;">
                    <img src="cid:evidence_audit" style="width:100%; border-radius:5px;">
                </div>
            </div>
        </body></html>
        """
        
        msg.attach(MIMEText(html, 'html'))
        att = MIMEImage(img_bytes)
        att.add_header('Content-ID', '<evidence_audit>')
        msg.attach(att)
        
        if SMTP_CONFIG['port'] == 465:
            s = smtplib.SMTP_SSL(SMTP_CONFIG['server'], SMTP_CONFIG['port'])
        else:
            s = smtplib.SMTP(SMTP_CONFIG['server'], SMTP_CONFIG['port'])
            s.starttls()

        s.login(SMTP_CONFIG['user'], SMTP_CONFIG['password'])
        s.sendmail(SMTP_CONFIG['user'], [to], msg.as_string())
        s.quit()
    except Exception as ex: 
        logging.error(f"Error mail auditoría: {ex}")

@router.post("/api/v2/tools/clean-no-ladder")
def clean_no_ladder(date_from: str = Body(..., embed=True), date_to: str = Body(..., embed=True)):
    logging.info(f"🧹 LIMPIEZA SIN ESCALERA START: {date_from} -> {date_to}")
    conn = get_db_connection()
    stats = { "checked": 0, "corrected_to_con": 0 }
    TARGET_EMAIL = os.getenv("ADMIN_EMAIL", "destinatario@example.com")

    try:
        monitor_data = get_status_returns(date_from, date_to, strict=False, alert_type="LOST")
        problematic_plates = [item['patente'] for item in monitor_data.get("data", []) if item.get('es_alerta')]

        if not problematic_plates: return {"ok": True, "msg": "Sin alertas."}

        for pat in problematic_plates:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT event_id, event_timestamp, has_escalera, COALESCE(img_auto, img_auto_thumb) as img_blob FROM events WHERE patente_norm = %s AND has_escalera = FALSE AND event_id NOT IN (SELECT event_id FROM ai_deep_clean_log) AND event_timestamp::date >= %s::date AND event_timestamp::date <= %s::date", (pat, date_from, date_to))
                pat_events = cur.fetchall()

            for item in pat_events:
                if not item['img_blob']: continue
                verdict = audit_image_analysis(bytes(item['img_blob']), None)
                
                with conn.cursor() as cur: cur.execute("INSERT INTO ai_deep_clean_log (event_id) VALUES (%s) ON CONFLICT DO NOTHING", (item['event_id'],)); conn.commit()
                stats["checked"] += 1

                if verdict.get('has_ladder', False):
                    with conn.cursor() as cur:
                        cur.execute("INSERT INTO events_user_override (event_id, user_has_escalera) VALUES (%s, TRUE) ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = TRUE", (item['event_id'],))
                        cur.execute("UPDATE events SET has_escalera = TRUE WHERE event_id = %s", (item['event_id'],))
                        conn.commit()
                    save_for_retraining(bytes(item['img_blob']), True, pat)
                    stats["corrected_to_con"] += 1
                    send_correction_email(TARGET_EMAIL, pat, bytes(item['img_blob']), "CON ESCALERA", verdict.get('reason',''), "#f0fdf4", "#166534", item['event_timestamp'].strftime("%d/%m %H:%M"))
        return {"ok": True, **stats}
    except Exception as e: return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})
    finally: conn.close()

@router.post("/api/v2/tools/deep-clean-ladders")
def deep_clean_ladders(date_from: str = Body(..., embed=True), date_to: str = Body(..., embed=True)):
    logging.info(f"🧹 DEEP CLEAN START: {date_from} -> {date_to}")
    conn = get_db_connection()
    stats = { "checked": 0, "corrected_to_con": 0, "corrected_to_sin": 0 }
    TARGET_EMAIL = os.getenv("ADMIN_EMAIL", "destinatario@example.com")
    try:
        monitor_data = get_status_returns(date_from, date_to, strict=False, alert_type="LOST")
        problematic_plates = [item['patente'] for item in monitor_data.get("data", []) if item.get('es_alerta')]
        if not problematic_plates: return {"ok": True, "msg": "Sin alertas."}

        for pat in problematic_plates:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT event_id, event_timestamp, has_escalera, COALESCE(img_auto, img_auto_thumb) as img_blob FROM events WHERE event_timestamp::date <= %s::date AND event_timestamp::date >= (%s::date - INTERVAL '30 days') AND patente_norm = %s AND event_id NOT IN (SELECT event_id FROM ai_deep_clean_log)", (date_to, date_from, pat))
                pat_events = cur.fetchall()

            for item in pat_events:
                if not item['img_blob']: continue
                verdict = audit_image_analysis(bytes(item['img_blob']), None)
                ia_ladder = verdict.get('has_ladder', False)
                
                with conn.cursor() as cur: cur.execute("INSERT INTO ai_deep_clean_log (event_id) VALUES (%s) ON CONFLICT DO NOTHING", (item['event_id'],)); conn.commit()
                stats["checked"] += 1

                if not item['has_escalera'] and ia_ladder:
                    with conn.cursor() as cur: cur.execute("INSERT INTO events_user_override (event_id, user_has_escalera) VALUES (%s, TRUE) ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = TRUE", (item['event_id'],)); cur.execute("UPDATE events SET has_escalera = TRUE WHERE event_id = %s", (item['event_id'],)); conn.commit()
                    save_for_retraining(bytes(item['img_blob']), True, pat)
                    stats["corrected_to_con"] += 1
                    send_correction_email(TARGET_EMAIL, pat, bytes(item['img_blob']), "CON ESCALERA", verdict.get('reason',''), "#f0fdf4", "#166534", item['event_timestamp'].strftime("%d/%m %H:%M"))
                elif item['has_escalera'] and not ia_ladder:
                    with conn.cursor() as cur: cur.execute("INSERT INTO events_user_override (event_id, user_has_escalera) VALUES (%s, FALSE) ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = FALSE", (item['event_id'],)); cur.execute("UPDATE events SET has_escalera = FALSE WHERE event_id = %s", (item['event_id'],)); conn.commit()
                    save_for_retraining(bytes(item['img_blob']), False, pat)
                    stats["corrected_to_sin"] += 1
                    send_correction_email(TARGET_EMAIL, pat, bytes(item['img_blob']), "SIN ESCALERA", verdict.get('reason',''), "#fff1f2", "#be123c", item['event_timestamp'].strftime("%d/%m %H:%M"))
        return {"ok": True, **stats}
    except Exception as e: return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})
    finally: conn.close()
@router.post("/api/v2/tools/external-audit-glm4")
def external_audit_glm4(date_from: str = Body(..., embed=True), date_to: str = Body(..., embed=True)):
    logging.info(f"🔍 AUDITORÍA EXTERNA GLM-4 START: {date_from} -> {date_to}")
    conn = get_db_connection()
    stats = { "checked": 0, "discrepancies": 0 }
    TARGET_EMAIL = os.getenv("ADMIN_EMAIL", "destinatario@example.com")

    try:
        # Obtenemos todos los eventos en el rango que no hayan sido auditados
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            sql = """
                SELECT event_id, event_timestamp, has_escalera, patente_norm, 
                       COALESCE(img_auto, img_auto_thumb) as img_blob 
                FROM events 
                WHERE event_timestamp::date >= %s::date 
                  AND event_timestamp::date <= %s::date
                  AND event_id NOT IN (SELECT event_id FROM ai_deep_clean_log)
                ORDER BY event_timestamp ASC
            """
            cur.execute(sql, (date_from, date_to))
            events = cur.fetchall()

        if not events:
            return {"ok": True, "msg": "No hay eventos nuevos para auditar en este rango."}

        for item in events:
            if not item['img_blob']: 
                continue
            
            # 1. Registrar que ya se auditó (para no repetir)
            with conn.cursor() as cur:
                cur.execute("INSERT INTO ai_deep_clean_log (event_id) VALUES (%s) ON CONFLICT DO NOTHING", (item['event_id'],))
                conn.commit()
            
            stats["checked"] += 1
            
            # 2. Consultar GLM-4
            verdict = audit_glm4_analysis(bytes(item['img_blob']))
            ia_ladder = verdict.get('has_ladder')
            
            # Si ia_ladder es None, es que falló la API, pasamos al siguiente
            if ia_ladder is None:
                continue

            current_ladder = item['has_escalera']
            
            # 3. Si hay discrepancia, modificar DB y notificar
            if ia_ladder != current_ladder:
                stats["discrepancies"] += 1
                
                # --- MODIFICAR BASE DE DATOS ---
                new_state = ia_ladder
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO events_user_override (event_id, user_has_escalera) VALUES (%s, %s) ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = %s", (item['event_id'], new_state, new_state))
                    cur.execute("UPDATE events SET has_escalera = %s WHERE event_id = %s", (new_state, item['event_id']))
                    conn.commit()
                save_for_retraining(bytes(item['img_blob']), new_state, item['patente_norm'])

                # --- ENVIAR EMAIL DE CORRECCIÓN ---
                send_correction_email(
                    TARGET_EMAIL, 
                    item['patente_norm'], 
                    bytes(item['img_blob']), 
                    "CON ESCALERA" if new_state else "SIN ESCALERA", 
                    f"[GLM-4 Auditor] {verdict.get('reason', 'Corrección automática')}", 
                    "#fef9c3", "#a16207", 
                    item['event_timestamp'].strftime("%d/%m %H:%M")
                )
                
        return {"ok": True, **stats}
    except Exception as e: 
        logging.error(f"Error Auditoría GLM-4: {e}")
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})
    finally: 
        conn.close()

@router.post("/api/v2/tools/prune-evidence")
def prune_evidence_endpoint():
    try:
        count, errs = cleanup_orphan_evidence()
        return {"ok": True, "deleted": count, "errors": errs}
    except Exception as e: return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})

@router.post("/api/v2/tools/run-llm-judge")
def run_llm_judge_retro():
    return {"ok": False, "error": "Use la auditoría manual desde mantenimiento"}

@router.post("/api/v2/tools/fix-ll000ll-manual")
def fix_ll000ll_manual(date_from: str = Body(..., embed=True), date_to: str = Body(..., embed=True)):
    logging.info(f"🔧 FIX LL000LL MANUAL START: {date_from} -> {date_to}")
    conn = get_db_connection()
    modified_count = 0
    corrected_list = []
    
    # Regex para LL000LL estrictro
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # 1. Buscar candidatos en events
            sql_find = """
                SELECT e.event_id, patente_norm, e.event_timestamp
                FROM events e
                LEFT JOIN events_user_override o ON e.event_id = o.event_id
                WHERE e.event_timestamp::date >= %s::date 
                  AND e.event_timestamp::date <= %s::date
                  AND COALESCE(o.user_plate, e.patente_norm) ~ '^LL[0-9]{3}LL$'
            """
            cur.execute(sql_find, (date_from, date_to))
            candidates = cur.fetchall()
            
            for row in candidates:
                old_plate = row['patente_norm']
                # Transformar: AB123CD -> AB123C?
                new_plate = old_plate[:-1] + "?"
                
                # Actualizar mediante Override
                cur.execute("""
                    INSERT INTO events_user_override (event_id, user_plate) 
                    VALUES (%s, %s) 
                    ON CONFLICT (event_id) 
                    DO UPDATE SET user_plate = EXCLUDED.user_plate
                """, (row['event_id'], new_plate))
                
                modified_count += 1
                corrected_list.append({
                    "fecha": row['event_timestamp'].strftime("%Y-%m-%d %H:%M"),
                    "original": old_plate,
                    "nueva": new_plate
                })
            
            conn.commit()
            
            # ENVIAR EMAIL DE REPORTE SI HUBO CAMBIOS
            if modified_count > 0:
                html_rows = ""
                for item in corrected_list:
                    html_rows += f"<tr><td>{item['fecha']}</td><td>{item['original']}</td><td>{item['nueva']}</td></tr>"
                
                html_body = f"""
                <html><body style="font-family:Arial; padding:20px;">
                    <div style="background:#eab308; color:white; padding:15px; border-radius:6px;">
                        <h3>🔧 Reporte de Corrección Manual LL000LL</h3>
                    </div>
                    <p>Se ha ejecutado la herramienta manual corrección de patentes.</p>
                    <p><b>Rango:</b> {date_from} al {date_to}</p>
                    <p><b>Total Corregidas:</b> {modified_count}</p>
                    
                    <table border="1" cellpadding="5" cellspacing="0" style="border-collapse:collapse; width:100%; max-width:600px; margin-top:20px;">
                        <tr style="background:#f3f4f6;"><th>Fecha</th><th>Original</th><th>Corregida</th></tr>
                        {html_rows}
                    </table>
                </body></html>
                """
                send_email_via_smtp([os.getenv("ADMIN_EMAIL", "destinatario@example.com")], f"🔧 Reporte Manual: {modified_count} patentes corregidas", html_body, [])

            return {"ok": True, "modified": modified_count}
            
    except Exception as e:
        conn.rollback()
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})
    finally:
        conn.close()

@router.post("/api/v2/events/manual-entry")
def manual_event_entry(
    plate: str = Body(..., embed=True),
    direction: str = Body(..., embed=True),
    has_escalera: bool = Body(..., embed=True),
    camera_id: int = Body(16, embed=True),
    img_plate_b64: str = Body(None, embed=True),
    img_auto_b64: str = Body(None, embed=True),
    event_timestamp: str = Body(None, embed=True)
):
    conn = get_db_connection()
    try:
        # 1. Decodificar imágenes
        def b64_to_bin(b64):
            if not b64: return None
            if "," in b64: b64 = b64.split(",")[1]
            return base64.b64decode(b64)

        bin_plate = b64_to_bin(img_plate_b64)
        bin_auto = b64_to_bin(img_auto_b64)

        if not bin_plate or not bin_auto:
            raise HTTPException(400, "Faltan imágenes")

        # 2. Generar track_id único para entrada manual (negativo para evitar colisión)
        track_id = int(time.time() * -1)

        # 3. Determinar Timestamp
        # Si viene string vacía o nula, usar NOW(). Si no, castear.
        ts_sql = "NOW()"
        ts_val = []
        
        if event_timestamp:
            ts_sql = "%s"
            ts_val = [event_timestamp]

        with conn.cursor() as cur:
            sql = f"""
            INSERT INTO events (
                track_id, camera_id, has_escalera, direccion, 
                img_auto, img_patente, img_auto_thumb, img_patente_thumb,
                patente_norm, patente_is_valid, event_timestamp
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, {ts_sql})
            RETURNING event_id
            """
            
            params = [
                track_id, camera_id, has_escalera, direction,
                bin_auto, bin_plate, bin_auto, bin_plate, # Usamos mismas para thumb en manual
                plate.upper().strip(), True
            ] + ts_val
            
            cur.execute(sql, tuple(params))
            new_id = cur.fetchone()[0]
            conn.commit()
            
            # Guardar para reentrenamiento
            save_for_retraining(bin_auto, has_escalera, plate.upper().strip())

            return {"ok": True, "event_id": new_id}
            
    except Exception as e:
        conn.rollback()
        logging.error(f"Error manual entry: {e}")
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})
    finally:
        conn.close()

@router.post("/api/v2/escalera/update")
@router.post("/api/escalera/update") # Compatibilidad
def api_esc_update(event_id: int = Body(..., embed=True), new_has_escalera: bool = Body(..., embed=True)):
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # 1. Obtener imagen para reentrenamiento antes de cambiar
            cur.execute("SELECT patente_norm, COALESCE(img_auto, img_auto_thumb) as img_blob FROM events WHERE event_id = %s", (event_id,))
            row = cur.fetchone()
            
            # 2. Actualizar Override
            cur.execute("INSERT INTO events_user_override (event_id, user_has_escalera) VALUES (%s, %s) ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = EXCLUDED.user_has_escalera", (event_id, new_has_escalera))
            # 3. Actualizar tabla principal para consistencia y velocidad
            cur.execute("UPDATE events SET has_escalera = %s WHERE event_id = %s", (new_has_escalera, event_id))
            conn.commit()
            
            # 4. Guardar para reentrenamiento
            if row and row['img_blob']:
                save_for_retraining(bytes(row['img_blob']), new_has_escalera, row['patente_norm'])
                
        return {"ok": True}
    except Exception as e:
        logging.error(f"Error updating escalator status: {e}")
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})
    finally:
        conn.close()

@router.post("/api/v2/ocr/update")
@router.post("/api/ocr/update") # Compatibilidad
def api_ocr_update(pid: int = Body(..., embed=True), user_plate: str=Body(None), user_auth: bool=Body(None)):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM events_user_override WHERE event_id=%s", (pid,))
            if cur.fetchone():
                if user_plate: cur.execute("UPDATE events_user_override SET user_plate=%s WHERE event_id=%s", (user_plate, pid))
                if user_auth is not None: cur.execute("UPDATE events_user_override SET user_auth=%s WHERE event_id=%s", (user_auth, pid))
            else:
                cur.execute("INSERT INTO events_user_override (event_id, user_plate, user_auth) VALUES (%s,%s,%s)", (pid, user_plate, user_auth))
            
            if user_auth and user_plate:
                cur.execute("INSERT INTO whitelist (plate) VALUES (%s) ON CONFLICT DO NOTHING", (user_plate,))
            conn.commit()
        return {"ok": True}
    except Exception as e:
        logging.error(f"Error updating OCR: {e}")
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)})
    finally:
        conn.close()

# --- AUDITORÍA NOCTURNA (POR RANGO HORARIO) ---

def task_night_audit(task_id, date_from, date_to, time_start, time_end):
    task = night_audit_tasks[task_id]
    logger.info(f"AUDIT {task_id}: Iniciando. Rango: {date_from} a {date_to}, {time_start} a {time_end}")
    try:
        from ultralytics import YOLO
        import torch
        import io
        import subprocess
        
        # 1. Cargar Modelo
        model = YOLO("yolov8m.pt")
        
        download_dir = "/srv/dashboard/static/download"
        report_dir = "/srv/dashboard/static/reports"
        os.makedirs(download_dir, exist_ok=True)
        os.makedirs(report_dir, exist_ok=True)

        found_vehicles = []
        
        # Parsear fechas (limpiar si viene con T00:00)
        clean_from = date_from[:10]
        clean_to = date_to[:10]
        start_date = datetime.strptime(clean_from, "%Y-%m-%d")
        end_date = datetime.strptime(clean_to, "%Y-%m-%d")

        # Parsear horas y minutos
        h_start, m_start = map(int, time_start.split(':'))
        h_end, m_end = map(int, time_end.split(':'))
        
        current_day = start_date
        total_days = (end_date - start_date).days + 1
        
        day_idx = 0
        while current_day <= end_date:
            time_slots = []
            
            # Determinamos si es un rango "Overnight" (ej: 20:00 a 06:00) o "Intraday" (ej: 08:30 a 18:00)
            total_min_start = h_start * 60 + m_start
            total_min_end = h_end * 60 + m_end
            is_overnight = total_min_end < total_min_start
            
            if not is_overnight:
                range_start = datetime.combine(current_day, datetime.min.time().replace(hour=h_start, minute=m_start))
                range_end = datetime.combine(current_day, datetime.min.time().replace(hour=h_end, minute=m_end))
            else:
                range_start = datetime.combine(current_day, datetime.min.time().replace(hour=h_start, minute=m_start))
                range_end = datetime.combine(current_day + timedelta(days=1), datetime.min.time().replace(hour=h_end, minute=m_end))
            
            # Generar slots de 5 min (más cortos para evitar timeouts largos)
            temp_slot = range_start
            while temp_slot < range_end:
                time_slots.append(temp_slot)
                temp_slot += timedelta(minutes=5)
            
            total_slots = len(time_slots)
            logger.info(f"AUDIT {task_id}: {current_day.date()} - Slots generados: {total_slots}")

            for slot_idx, slot_start in enumerate(time_slots):
                # Asegurarse de no pasarnos del end global
                slot_end = min(slot_start + timedelta(minutes=5), range_end)
                duration_sec = int((slot_end - slot_start).total_seconds())
                if duration_sec <= 0: continue

                # Actualizar progreso
                overall_progress = int(((day_idx + (slot_idx / total_slots)) / total_days) * 95)
                task["progress"] = overall_progress
                task["msg"] = f"Descargando {slot_start.strftime('%d/%m %H:%M')}..."
                
                # A. Descargar Fragmento
                filename = f"audit_{task_id}_{slot_start.strftime('%Y%m%d_%H%M%S')}.mp4"
                temp_video = os.path.join(download_dir, filename)
                
                rtsp_url = f"rtsp://{NVR_USER}:{NVR_PASS}@{NVR_IP}:{NVR_PORT}/cam/playback?channel=16&starttime={slot_start.strftime('%Y_%m_%d_%H_%M_%S')}&endtime={slot_end.strftime('%Y_%m_%d_%H_%M_%S')}"
                
                logger.info(f"AUDIT {task_id}: Slot {slot_start.strftime('%H:%M')} -> Descargando {duration_sec}s...")
                
                try:
                    # Aumentamos timeout a x2 + 120s por si el NVR es lento o satura
                    res_ffmpeg = subprocess.run([
                        "ffmpeg", "-y", "-rtsp_transport", "tcp", "-i", rtsp_url, 
                        "-t", str(duration_sec), "-c", "copy", "-avoid_negative_ts", "make_zero", temp_video
                    ], capture_output=True, timeout=duration_sec * 2 + 120)
                    
                    if res_ffmpeg.returncode != 0:
                        logger.error(f"AUDIT {task_id}: FFmpeg error (code {res_ffmpeg.returncode}). URL: {rtsp_url}")
                        logger.error(f"AUDIT {task_id}: Stderr: {res_ffmpeg.stderr.decode()[-500:]}")
                except subprocess.TimeoutExpired:
                    logger.warning(f"AUDIT {task_id}: Timeout en descarga slot {slot_start}")
                    # A veces ffmpeg se queda colgado pero descargó parte del video
                    if not os.path.exists(temp_video) or os.path.getsize(temp_video) < 1000:
                        if os.path.exists(temp_video): os.remove(temp_video)
                        continue
                except Exception as e:
                    logger.error(f"AUDIT {task_id}: Error ejecución ffmpeg: {e}")
                    continue

                if not os.path.exists(temp_video) or os.path.getsize(temp_video) < 1000:
                    logger.warning(f"AUDIT {task_id}: Video no descargado o vacío para slot {slot_start}")
                    task["msg"] = f"Error: NVR no envió video {slot_start.strftime('%H:%M')}"
                    if os.path.exists(temp_video): os.remove(temp_video)
                    continue

                # B. Analizar Video
                task["msg"] = f"Analizando {slot_start.strftime('%d/%m %H:%M')}..."
                cap = cv2.VideoCapture(temp_video)
                
                # Obtener info real del video
                total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                if total_frames <= 0:
                    cap.release()
                    if os.path.exists(temp_video): os.remove(temp_video)
                    continue
                
                # Calcular FPS real para sincronización exacta
                real_fps = total_frames / duration_sec
                # Analizar cada 0.3 - 0.5 segundos aprox para no saltear autos rápidos
                frame_step = max(1, int(real_fps * 0.5)) 
                
                logger.info(f"AUDIT {task_id}: Slot {slot_start.strftime('%H:%M')} -> Analizando {total_frames} frames (Real FPS: {real_fps:.2f})...")
                
                f_count = 0
                f_idx = 0
                last_box = None # Para deduplicación
                
                while True:
                    ret, frame = cap.read()
                    if not ret: break
                    
                    if f_idx % frame_step == 0:
                        results = model.predict(frame, classes=[2, 5, 7], conf=0.3, verbose=False)
                        if results and len(results[0].boxes) > 0:
                            box = results[0].boxes[0]
                            xyxy = box.xyxy[0].tolist() # [x1, y1, x2, y2]
                            
                            # Deduplicación: Si la caja es casi igual a la anterior (< 10% de cambio), saltar
                            if last_box:
                                diff = sum(abs(xyxy[i] - last_box[i]) for i in range(4))
                                if diff < 50: # Umbral de movimiento
                                    f_idx += 1
                                    continue
                            
                            f_count += 1
                            last_box = xyxy
                            
                            bx1, by1, bx2, by2 = map(int, xyxy)
                            # Padding más generoso (100px) para mejor contexto
                            ph, pw = frame.shape[:2]
                            bx1, by1 = max(0, bx1-100), max(0, by1-80)
                            bx2, by2 = min(pw, bx2+100), min(ph, by2+80)
                            
                            crop = frame[by1:by2, bx1:bx2]
                            _, buffer = cv2.imencode('.jpg', crop, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                            
                            # Tiempo exacto sincronizado
                            sec_in_video = f_idx / real_fps
                            ts_actual = slot_start + timedelta(seconds=sec_in_video)
                            
                            found_vehicles.append({
                                "id": f"V_{ts_actual.strftime('%H%M%S')}",
                                "ts": ts_actual.strftime("%Y-%m-%d %H:%M:%S"),
                                "patente": "Detectado",
                                "img_b64": base64.b64encode(buffer).decode('utf-8')
                            })
                            # Saltamos 2 segundos tras una detección para capturar el siguiente vehículo
                            f_idx += int(real_fps * 2)
                            continue
                            
                    f_idx += 1
                
                cap.release()
                logger.info(f"AUDIT {task_id}: Slot {slot_start.strftime('%H:%M')} finalizado. Detecciones: {f_count}")
                
                # C. Borrar Video
                if os.path.exists(temp_video): os.remove(temp_video)


            current_day += timedelta(days=1)
            day_idx += 1
        
        # 2. Generar PDF Final
        if found_vehicles:
            logger.info(f"AUDIT {task_id}: Generando PDF con {len(found_vehicles)} vehículos.")
            filename_pdf = f"audit_night_{task_id}.pdf"
            filepath_pdf = os.path.join(report_dir, filename_pdf)
            
            p = canvas.Canvas(filepath_pdf, pagesize=A4)
            w, h = A4
            
            p.setFont("Helvetica-Bold", 16)
            p.drawString(2*cm, h-2*cm, "Auditoría de Video Directa (NVR)")
            p.setFont("Helvetica", 10)
            p.drawString(2*cm, h-2.6*cm, f"Rango: {date_from} {time_start} a {date_to} {time_end}")
            p.drawString(2*cm, h-3.1*cm, f"Vehículos Detectados: {len(found_vehicles)}")
            
            y_pos = h - 5*cm
            for v in found_vehicles:
                if y_pos < 6*cm:
                    p.showPage()
                    y_pos = h - 2*cm
                
                p.setStrokeColor(colors.black)
                p.setLineWidth(0.5)
                p.rect(1.8*cm, y_pos-4.5*cm, 17.4*cm, 4.8*cm)
                
                p.setFont("Helvetica-Bold", 11)
                p.drawString(2.3*cm, y_pos-0.5*cm, f"Detección: {v['id']}")
                p.setFont("Helvetica", 10)
                p.drawString(2.3*cm, y_pos-1.1*cm, f"Fecha/Hora: {v['ts']}")
                
                try:
                    img_data = base64.b64decode(v['img_b64'])
                    img_read = ImageReader(io.BytesIO(img_data))
                    p.drawImage(img_read, 10*cm, y_pos-4.2*cm, width=8*cm, height=4*cm, preserveAspectRatio=True)
                except:
                    p.drawString(11*cm, y_pos-2*cm, "[Error Imagen]")
                
                y_pos -= 5.5*cm
                
            p.save()
            task["pdf_url"] = f"/static/reports/{filename_pdf}"
            task["msg"] = f"Completado. {len(found_vehicles)} detecciones."
            # Guardamos las detecciones para el UI (limitado a 30 por rendimiento)
            task["detections"] = found_vehicles[:30]
        else:
            task["msg"] = "No se encontraron vehículos en el rango horario."
            task["detections"] = []
            logger.info(f"AUDIT {task_id}: Finalizado sin hallazgos.")

        task["status"] = "completed"
        task["progress"] = 100
        
    except Exception as e:
        logging.error(f"Error en Night Audit: {e}")
        task["status"] = "failed"
        task["msg"] = str(e)


@router.post("/api/v2/tools/night-audit/start")
def start_night_audit(
    date_from: str = Body(..., embed=True),
    date_to: str = Body(..., embed=True),
    time_start: str = Body("20:00", embed=True),
    time_end: str = Body("06:00", embed=True)
):
    task_id = str(int(time.time()))
    night_audit_tasks[task_id] = {
        "status": "processing",
        "progress": 0,
        "msg": "Iniciando...",
        "pdf_url": None
    }
    
    t = threading.Thread(target=task_night_audit, args=(task_id, date_from, date_to, time_start, time_end))
    t.start()
    
    return {"ok": True, "task_id": task_id}


@router.get("/api/v2/tools/night-audit/status/{task_id}")
def get_night_audit_status(task_id: str):
    if task_id not in night_audit_tasks:
        raise HTTPException(404, "Tarea no encontrada")
    return night_audit_tasks[task_id]
@router.get("/api/v2/config/night-detection")
def get_night_detection_config():
    if not os.path.exists(NIGHT_DETECTION_CONFIG_PATH):
        return {
            "enabled": False,
            "start_time": "20:00",
            "end_time": "06:00",
            "emails": os.getenv("ADMIN_EMAIL", "destinatario@example.com")
        }
    with open(NIGHT_DETECTION_CONFIG_PATH, 'r') as f:
        return json.load(f)

@router.post("/api/v2/config/night-detection")
def save_night_detection_config(data: dict = Body(...)):
    with open(NIGHT_DETECTION_CONFIG_PATH, 'w') as f:
        json.dump(data, f, indent=4)
    return {"ok": True}
