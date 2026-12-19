import os, io, base64, cv2, smtplib, subprocess, logging, glob, json
import numpy as np
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from email.mime.application import MIMEApplication
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from psycopg2.extras import RealDictCursor
from openai import OpenAI
from app.config import NVR_USER, NVR_PASS, NVR_IP, NVR_PORT, EVIDENCE_DIR, SMTP_CONFIG, download_semaphore, OPENROUTER_API_KEY, LLM_MODEL, DASHBOARD_BASE_URL
from app.database import get_db_connection

def process_image_for_display(img_bytes):
    if not img_bytes: return None
    try:
        nparr = np.frombuffer(img_bytes, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None: return None
        h, w = img.shape[:2]
        if (w / h) > 4.0: # Recorte panorámico
            target_w = int(h * 2.5)
            if target_w < w:
                center_x = w // 2
                img = img[:, max(0, center_x - (target_w // 2)):min(w, center_x + (target_w // 2))]
        success, buffer = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        return base64.b64encode(buffer).decode('utf-8') if success else None
    except: return None

def download_forensic_clip(channel, event_ts, event_id, suffix):
    try:
        if not event_ts: return None
        start_dt, end_dt = event_ts - timedelta(seconds=5), event_ts + timedelta(seconds=55)
        filename = f"evidence_{event_id}_{suffix}.mp4"
        tmp_path, final_path = f"/tmp/raw_{event_id}_{suffix}.mp4", os.path.join(EVIDENCE_DIR, filename)
        
        if os.path.exists(final_path) and os.path.getsize(final_path) > 0: return filename
        if not download_semaphore.acquire(timeout=300): return None

        try:
            rtsp_url = f"rtsp://{NVR_USER}:{NVR_PASS}@{NVR_IP}:{NVR_PORT}/cam/playback?channel={channel}&starttime={start_dt.strftime('%Y_%m_%d_%H_%M_%S')}&endtime={end_dt.strftime('%Y_%m_%d_%H_%M_%S')}"
            subprocess.run(["ffmpeg", "-y", "-rtsp_transport", "tcp", "-i", rtsp_url, "-c", "copy", "-fflags", "+genpts", "-avoid_negative_ts", "make_zero", tmp_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
            if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
                subprocess.run(["ffmpeg", "-y", "-i", tmp_path, "-vf", "fps=10,scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p", final_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
                os.remove(tmp_path)
                return filename
            return None
        finally: download_semaphore.release()
    except Exception as e: logging.error(f"Error forense {suffix}: {e}"); return None

def draw_b64_image(c, b64_str, x, y, max_w, max_h):
    if not b64_str: return
    try: c.drawImage(ImageReader(io.BytesIO(base64.b64decode(b64_str))), x, y, width=max_w, height=max_h, mask='auto', preserveAspectRatio=True, anchor='c')
    except: pass

def generate_history_pdf(patente, trips):
    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=A4)
    w, h = A4
    p.setFont("Helvetica-Bold", 18); p.drawString(2 * cm, h - 2 * cm, f"Incidente Vehículo: {patente}")
    p.setFont("Helvetica", 10); p.drawString(2 * cm, h - 2.8 * cm, f"Generado: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    y = h - 4 * cm
    for trip in trips:
        p.setStrokeColor(colors.red); p.setLineWidth(2); p.rect(1.5*cm, y-3.5*cm, 18*cm, 4*cm, fill=0)
        p.setFont("Helvetica-Bold", 12); p.setFillColor(colors.red); p.drawString(2*cm, y, f"ALERTA: {trip['estado']}")
        p.setFillColor(colors.black); p.setFont("Helvetica", 10)
        if trip['salida']:
            p.drawString(2*cm, y-1*cm, "SALIDA → (Evidencia):"); p.drawString(6*cm, y-1*cm, f"{trip['salida']['hora']} - {trip['salida']['escalera']} escalera")
            if 'patente' in trip['salida']: draw_b64_image(p, trip['salida']['patente'], 13*cm, y-2.2*cm, 3*cm, 1.5*cm)
            if 'auto' in trip['salida']: draw_b64_image(p, trip['salida']['auto'], 16.5*cm, y-2.2*cm, 3*cm, 1.5*cm)
        if trip['entrada']:
            p.drawString(2*cm, y-2.5*cm, "← ENTRADA (Incidente):"); p.drawString(6*cm, y-2.5*cm, f"{trip['entrada']['hora']} - {trip['entrada']['escalera']} escalera")
            if 'patente' in trip['entrada']: draw_b64_image(p, trip['entrada']['patente'], 13*cm, y-3.7*cm, 3*cm, 1.5*cm)
            if 'auto' in trip['entrada']: draw_b64_image(p, trip['entrada']['auto'], 16.5*cm, y-3.7*cm, 3*cm, 1.5*cm)
        y -= 5 * cm
    p.save(); buffer.seek(0); return buffer

def send_rich_alert_email(to_emails, patente, pdf_buffer, date_str, img_salida_b64, img_entrada_b64, event_id_in, is_test=False):
    if not SMTP_CONFIG['user'] or not SMTP_CONFIG['password']: return False, "SMTP no config"
    recipients = [e.strip() for e in to_emails if e.strip()]
    if not recipients: return False, "Sin destinatarios"
    
    msg = MIMEMultipart('related')
    msg['From'] = f"Escalera AI Monitor <{SMTP_CONFIG['user']}>"; msg['To'] = ", ".join(recipients)
    msg['Subject'] = f"{'🧪 TEST SMTP:' if is_test else '🚨 ALERTA SEGURIDAD:'} {patente} - {date_str}"
    
    html = f"""<html><body style="font-family:Arial;padding:20px;"><div style="max-width:600px;margin:0 auto;border:1px solid #ccc;">
    <div style="background:#ef4444;color:white;padding:15px;text-align:center;"><h2>⚠️ INCIDENTE DETECTADO</h2></div>
    <div style="padding:20px;text-align:center;"><p>{patente} salió con escalera y regresó sin ella.</p><p>{date_str}</p>
    <table width="100%"><tr>
    <td align="center"><div style="color:#10b981;font-weight:bold;">SALIDA (Con) →</div><img src="cid:img_salida" style="width:200px;border:2px solid #10b981;"></td>
    <td align="center"><div style="color:#ef4444;font-weight:bold;">← ENTRADA (Sin)</div><img src="cid:img_entrada" style="width:200px;border:2px solid #ef4444;"></td>
    </tr></table><br><a href="{DASHBOARD_BASE_URL}/forence?id={event_id_in}" style="background:#dc2626;color:white;padding:10px;text-decoration:none;">📺 VER VIDEO</a></div></div></body></html>"""
    
    msg.attach(MIMEText(html, 'html'))
    if img_salida_b64: 
        i = MIMEImage(base64.b64decode(img_salida_b64)); i.add_header('Content-ID', '<img_salida>'); msg.attach(i)
    if img_entrada_b64: 
        i = MIMEImage(base64.b64decode(img_entrada_b64)); i.add_header('Content-ID', '<img_entrada>'); msg.attach(i)
    if pdf_buffer: 
        a = MIMEApplication(pdf_buffer.getvalue(), name=f"R_{patente}.pdf"); a['Content-Disposition'] = f'attachment; filename="R_{patente}.pdf"'; msg.attach(a)

    try:
        s = smtplib.SMTP(SMTP_CONFIG['server'], SMTP_CONFIG['port']); s.starttls()
        s.login(SMTP_CONFIG['user'], SMTP_CONFIG['password']); s.sendmail(SMTP_CONFIG['user'], recipients, msg.as_string()); s.quit()
        return True, "OK"
    except Exception as e: return False, str(e)

# --- NUEVAS FUNCIONES JUEZ IA ---

def combine_images_side_by_side(img_bytes_left, img_bytes_right):
    """Une dos imágenes horizontalmente para enviarlas al LLM"""
    try:
        if not img_bytes_left or not img_bytes_right: return None
        
        # Decodificar bytes a numpy array
        nparr1 = np.frombuffer(img_bytes_left, np.uint8)
        img1 = cv2.imdecode(nparr1, cv2.IMREAD_COLOR)
        
        nparr2 = np.frombuffer(img_bytes_right, np.uint8)
        img2 = cv2.imdecode(nparr2, cv2.IMREAD_COLOR)
        
        if img1 is None or img2 is None: return None

        # Redimensionar para que tengan la misma altura
        h1, w1 = img1.shape[:2]
        h2, w2 = img2.shape[:2]
        
        target_h = max(h1, h2)
        # Resize img1
        if h1 != target_h:
            scale = target_h / h1
            img1 = cv2.resize(img1, (int(w1 * scale), target_h))
        # Resize img2
        if h2 != target_h:
            scale = target_h / h2
            img2 = cv2.resize(img2, (int(w2 * scale), target_h))

        # Unir horizontalmente con una línea negra en medio
        separator = np.zeros((target_h, 10, 3), dtype=np.uint8)
        combined = np.hstack((img1, separator, img2))
        
        # Encode a JPG y luego Base64
        success, buffer = cv2.imencode('.jpg', combined, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not success: return None
        return base64.b64encode(buffer).decode('utf-8')
    except Exception as e:
        logging.error(f"Error combinando imágenes: {e}")
        return None

def consult_llm_judge(img_bytes_out, img_bytes_in):
    """
    Actúa como Juez. Retorna dict: { 'is_false_positive': bool, 'reason': str }
    """
    if not OPENROUTER_API_KEY:
        return {'is_false_positive': False, 'reason': 'No API Key'}

    combined_b64 = combine_images_side_by_side(img_bytes_out, img_bytes_in)
    if not combined_b64:
        return {'is_false_positive': False, 'reason': 'Error imagen'}

    client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_API_KEY)
    
    prompt = """
    Actúa como un Juez de Seguridad Experto.
    Tienes una imagen compuesta:
    - IZQUIERDA: Vehículo SALIENDO (Referencia).
    - DERECHA: Vehículo ENTRANDO (Incidente).
    
    El sistema automático dice: "El vehículo SALIÓ CON ESCALERA y REGRESÓ SIN ELLA".
    
    Tu tarea: Verificar visualmente la logica de El vehículo SALIÓ CON ESCALERA y REGRESÓ SIN ELLA
    la imagen del vehiculo tiene la escalare arriba del techo del vehiculos son autos que se utilizan para instalaciones 
     Reglas:
    1. Primero entiende la logica la alarma se da si salio con escalera y regreso sin ella.
    2. Despues identifica si es el mismo vehiculo en ambas imagenes.
    2. Ten en cuenta cambios de luz, ángulo o perspectiva.
    3. Responde estrictamente en formato JSON.
    4. Recuerda es un falso positivo cuando el mismo vehiculo perdio la escalera salio con ella y volvio sin ella. 

    Formato JSON:
    {
        "is_false_positive": true/false, 
        "reason": "breve explicación en español"
    }
    (true significa que SI hay escalera en la derecha, el sistema se equivocó).
    """

    try:
        completion = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": "Eres un sistema de visión artificial JSON estricto."},
                {
                    "role": "user", 
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{combined_b64}"}}
                    ]
                }
            ],
            response_format={"type": "json_object"}
        )
        content = completion.choices[0].message.content
        return json.loads(content)
    except Exception as e:
        logging.error(f"Error LLM Juez: {e}")
        return {'is_false_positive': False, 'reason': str(e)}

def send_judge_correction_email(patente, date_str, img_combined_b64, llm_reason):
    """Envía reporte solo al admin cuando el LLM corrige al sistema"""
    recipient = SMTP_CONFIG.get('admin_email')
    if not recipient: return False
    
    msg = MIMEMultipart('related')
    msg['From'] = f"Escalera AI Juez <{SMTP_CONFIG['user']}>"
    msg['To'] = recipient
    msg['Subject'] = f"⚖️ JUEZ AI: Falso Positivo Corregido - {patente}"
    
    html = f"""
    <html><body style="font-family:Arial;padding:20px;background:#f4f4f5;">
    <div style="max-width:600px;margin:0 auto;background:white;border-radius:8px;overflow:hidden;box-shadow:0 2px 5px rgba(0,0,0,0.1);">
        <div style="background:#2563eb;color:white;padding:15px;text-align:center;">
            <h2>⚖️ INTERVENCIÓN DEL JUEZ IA</h2>
        </div>
        <div style="padding:20px;">
            <p><strong>Evento:</strong> {patente} - {date_str}</p>
            <p style="background:#fee2e2;padding:10px;border-radius:4px;border:1px solid #fecaca;">
                ❌ <strong>Sistema:</strong> Detectó "Pérdida de Escalera" (Alerta cancelada).
            </p>
            <p style="background:#dcfce7;padding:10px;border-radius:4px;border:1px solid #bbf7d0;">
                ✅ <strong>Juez LLM:</strong> Detectó la escalera visualmente.
            </p>
            <p><strong>Motivo IA:</strong> {llm_reason}</p>
            
            <div style="text-align:center;margin:20px 0;">
                <img src="cid:img_evidence" style="width:100%;border-radius:4px;border:1px solid #ddd;">
                <p style="font-size:12px;color:#666;">Izq: Salida | Der: Entrada</p>
            </div>
            
            <p style="font-size:12px;color:#888;">El registro ha sido corregido automáticamente en la base de datos (Entrada marcada CON escalera).</p>
        </div>
    </div>
    </body></html>
    """
    
    msg.attach(MIMEText(html, 'html'))
    if img_combined_b64:
        i = MIMEImage(base64.b64decode(img_combined_b64)); i.add_header('Content-ID', '<img_evidence>'); msg.attach(i)

    try:
        s = smtplib.SMTP(SMTP_CONFIG['server'], SMTP_CONFIG['port']); s.starttls()
        s.login(SMTP_CONFIG['user'], SMTP_CONFIG['password']); s.sendmail(SMTP_CONFIG['user'], [recipient], msg.as_string()); s.quit()
        return True
    except Exception as e: 
        logging.error(f"Error mail juez: {e}")
        return False

# --- FUNCIÓN DE LIMPIEZA ---

def cleanup_orphan_evidence():
    """
    Elimina archivos de evidencia que ya no corresponden a una alerta activa
    (por ejemplo, falsos positivos corregidos manualmente).
    Mantiene solo evidencias de eventos que cumplen:
      - Alerta LOST (Entra SIN, Salió CON)
      - Strict (Tiene evidencia de salida confirmada)
      - Respeta overrides de usuario.
    """
    deleted_count = 0
    errors = []

    # 1. Obtener IDs de alertas VÁLIDAS actuales (Lógica estricta)
    valid_event_ids = set()
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            # Esta query busca EXACTAMENTE lo mismo que el filtro "LOST" + "STRICT"
            sql = """
            SELECT e_in.event_id
            FROM events e_in
            LEFT JOIN events_user_override o_in ON e_in.event_id = o_in.event_id
            JOIN LATERAL (
                SELECT COALESCE(o2.user_direction, e2.direccion) as direction, 
                       COALESCE(o2.user_has_escalera, e2.has_escalera) as has_escalera
                FROM events e2 
                LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id
                WHERE COALESCE(o2.user_plate, e2.patente_norm) = COALESCE(o_in.user_plate, e_in.patente_norm)
                  AND e2.event_timestamp < e_in.event_timestamp
                ORDER BY e2.event_timestamp DESC 
                LIMIT 1
            ) prev ON TRUE
            WHERE 
                  -- Condición de Alerta LOST
                  COALESCE(o_in.user_direction, e_in.direccion) = 'IN'
              AND COALESCE(o_in.user_has_escalera, e_in.has_escalera) = FALSE
                  -- Condición Estricta (Con evidencia visual)
              AND prev.direction = 'OUT' 
              AND prev.has_escalera = TRUE
            """
            cur.execute(sql)
            rows = cur.fetchall()
            valid_event_ids = {r[0] for r in rows}
    except Exception as e:
        logging.error(f"Error consultando DB para limpieza: {e}")
        return 0, [str(e)]
    finally:
        conn.close()

    # 2. Escanear directorio de evidencias
    files = glob.glob(os.path.join(EVIDENCE_DIR, "evidence_*.mp4"))
    
    for file_path in files:
        filename = os.path.basename(file_path)
        try:
            # Extraer ID: evidence_12345_IN.mp4 -> 12345
            parts = filename.split('_')
            if len(parts) >= 2 and parts[1].isdigit():
                eid = int(parts[1])
                
                # Si el ID del video NO está en la lista de alertas válidas, se borra.
                if eid not in valid_event_ids:
                    os.remove(file_path)
                    deleted_count += 1
                    logging.info(f"🧹 Limpieza: Borrado {filename} (ya no es alerta válida)")
        except Exception as e:
            errors.append(f"Error borrando {filename}: {str(e)}")

    return deleted_count, errors