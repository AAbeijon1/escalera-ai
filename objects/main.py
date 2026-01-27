#!/usr/bin/env python3
"""
Tracker ligero (sin guardar archivos en disco)
ID de track: CAMARA(2) + HHMM(4) + YOLO_TRACK_ID(05d)
Ej: Cámara 16, 07:57, track YOLO=143 → 16075700143
"""
import os
import cv2
import numpy as np
import yaml, json, smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from ultralytics import YOLO
from collections import defaultdict
from shapely.geometry import Point, Polygon
import glob
import time
import re
from datetime import datetime, timedelta
import psycopg2
from dotenv import load_dotenv
import subprocess
import sys
import logging
import traceback

# --- Logging ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)


load_dotenv()

# Validar variables críticas para SSH
REQUIRED_ENV = ["DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD"]
missing = [k for k in REQUIRED_ENV if not os.getenv(k)]
if missing:
    logger.critical(f"❌ Variables de entorno faltantes: {', '.join(missing)}")
    sys.exit(1)

# SSH vars (opcionales, pero si están, deben estar completas)
SSH_REQUIRED = ["HOSTNAME", "USER", "SSH_PORT"]
ssh_vars = {k: os.getenv(k) for k in SSH_REQUIRED}
ssh_enabled = all(ssh_vars.values())
if not ssh_enabled and any(ssh_vars.values()):
    logger.warning("⚠️  Solo algunas variables SSH definidas. Borrado remoto desactivado.")

# --- Modelos ---
VEHICLE_MODEL_PATH = "/srv/objects/models/yolov8n.pt"
VEHICLE_MODEL_M_PATH = "/srv/objects/models/yolov8m.pt"
PARTS_MODEL_PATH   = "/srv/objects/models/escaleras.pt"

VEHICLE_CLASSES = {2, 5, 7}   # car, bus, truck
CHECK_INTERVAL  = int(os.getenv("CHECK_INTERVAL", "10"))  # segundos
YOLO_CONF_VEHICLE = float(os.getenv("YOLO_CONF_VEHICLE", "0.25"))
YOLO_CONF_PLATE   = float(os.getenv("YOLO_CONF_PLATE", "0.25"))

# --- Config Nocturna ---
NIGHT_DETECTION_CONFIG_PATH = "/srv/dashboard/config/night_detection.json"
YOLO_CONF_NIGHT = float(os.getenv("YOLO_CONF_NIGHT", "0.2"))

# --- DB ---
def get_db_connection():
    return psycopg2.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
    )
# --- CONFIG NOCTURNA ---
def get_night_config():
    if not os.path.exists(NIGHT_DETECTION_CONFIG_PATH):
        return None
    try:
        with open(NIGHT_DETECTION_CONFIG_PATH, 'r') as f:
            return json.load(f)
    except:
        return None

def is_night_time(dt, config):
    if not config or not config.get('enabled'):
        return False
    
    start_str = config.get('start_time', '20:00')
    end_str = config.get('end_time', '06:00')
    
    h_start, m_start = map(int, start_str.split(':'))
    h_end, m_end = map(int, end_str.split(':'))
    
    current_time = dt.time()
    start_time = dt.time().replace(hour=h_start, minute=m_start, second=0, microsecond=0)
    end_time = dt.time().replace(hour=h_end, minute=m_end, second=0, microsecond=0)
    
    if start_time < end_time:
        return start_time <= current_time <= end_time
    else: # Cruza medianoche
        return current_time >= start_time or current_time <= end_time

def send_night_alert_email(img_bytes, ts_str, emails_str):
    if not emails_str: return
    recipients = [e.strip() for e in emails_str.split(',') if e.strip()]
    if not recipients: return

    smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", 587))
    smtp_user = os.getenv("SMTP_USER")
    smtp_pass = os.getenv("SMTP_PASSWORD")

    if not smtp_user or not smtp_pass:
        logger.warning("⚠️ SMTP no configurado para alerta nocturna")
        return

    try:
        msg = MIMEMultipart('related')
        msg['Subject'] = f"🏎️ ALERTA NOCTURNA: Vehículo Detectado - {ts_str}"
        msg['From'] = f"Monitor Nocturno Escalera <{smtp_user}>"
        msg['To'] = ", ".join(recipients)

        html = f"""
        <html><body style="font-family:Arial;padding:20px;background:#1e1e2e;color:white;">
            <div style="max-width:500px;margin:0 auto;border:1px solid #444;border-radius:10px;overflow:hidden;background:#2d2d44;">
                <div style="background:#8b5cf6;padding:15px;text-align:center;"><h2>ALERTA NOCTURNA</h2></div>
                <div style="padding:20px;">
                    <p>Se ha detectado un vehículo durante el horario de vigilancia nocturna.</p>
                    <p><strong>Fecha/Hora:</strong> {ts_str}</p>
                    <div style="text-align:center;margin-top:20px;">
                        <img src="cid:vehiculo" style="width:100%;border-radius:5px;border:1px solid #8b5cf6;">
                    </div>
                </div>
            </div>
        </body></html>
        """
        msg.attach(MIMEText(html, 'html'))
        img = MIMEImage(img_bytes)
        img.add_header('Content-ID', '<vehiculo>')
        msg.attach(img)

        if smtp_port == 465:
            server = smtplib.SMTP_SSL(smtp_server, smtp_port)
        else:
            server = smtplib.SMTP(smtp_server, smtp_port)
            server.starttls()
        
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, recipients, msg.as_string())
        server.quit()
        logger.info(f"📧 Email de alerta nocturna enviado a {len(recipients)} destinatarios.")
    except Exception as e:
        logger.error(f"❌ Error enviando email nocturno: {e}")


# --- LOCAL: borrado en disco ---
def delete_local_file(cam_id: int, filename: str) -> bool:
    # Mapear cam_id → directorio local de origen (usar .env)
    local_dirs = {
        16: os.getenv("ORIGEN_CAM16_DIRECTORY"), 
        17: os.getenv("ORIGEN_CAM17_DIRECTORY"),
    }
    
    local_dir = local_dirs.get(cam_id)
    
    if not local_dir:
        logger.warning(f"⚠️  Cam ID {cam_id} no tiene directorio local configurado.")
        return False

    # Construir ruta completa
    file_path = os.path.join(local_dir, filename)

    try:
        # Verificar si existe antes de intentar borrar
        if not os.path.exists(file_path):
            logger.warning(f"⚠️  Archivo no encontrado para borrar: {file_path}")
            return False

        logger.info(f"🗑️  Borrando local: {file_path}")
        os.remove(file_path) # Esta es la función clave
        
        logger.info(f"✅ Archivo local borrado: {filename}")
        return True

    except PermissionError:
        logger.error(f"⛔ Permiso denegado al borrar: {file_path}")
        return False
    except Exception as e:
        logger.error(f"💥 Excepción en delete_local_file: {e}", exc_info=True)
        return False


# --- SSH: borrado remoto ---
def delete_remote_file(cam_id: int, filename: str) -> bool:
    if not ssh_enabled:
        logger.debug("⏭️  Borrado remoto desactivado (faltan variables SSH)")
        return False

    # Mapear cam_id → directorio remoto (usar .env)
    remote_dirs = {
        16: os.getenv("REMOTE_CAM16_DIRECTORY"),
        17: os.getenv("REMOTE_CAM17_DIRECTORY"),
    }
    remote_dir = remote_dirs.get(cam_id)
    if not remote_dir:
        logger.warning(f"⚠️  Cam ID {cam_id} no tiene directorio remoto configurado.")
        return False

    remote_path = os.path.join(remote_dir, filename)
    cmd = [
        "ssh",
        "-p", ssh_vars["SSH_PORT"],
        "-o", "ConnectTimeout=10",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=no",
        f"{ssh_vars['USER']}@{ssh_vars['HOSTNAME']}",
        "rm", "-f", remote_path
    ]

    try:
        logger.info(f"📤 Borrando remoto: {remote_path}")
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if result.returncode == 0:
            logger.info(f"✅ Archivo remoto borrado: {filename}")
            return True
        else:
            stderr = result.stderr.strip() or result.stdout.strip()
            logger.error(f"❌ Falló borrado remoto ({result.returncode}): {stderr}")
            return False
    except subprocess.TimeoutExpired:
        logger.error("❌ Timeout al borrar archivo remoto")
        return False
    except Exception as e:
        logger.error(f"💥 Excepción en delete_remote_file: {e}", exc_info=True)
        return False

# --- ROI ---
def normalize_polygon(coords):
    if not coords:
        return None
    # Soporta [[x1,y1],[x2,y2],...] o [[[x1,y1],[x2,y2],...]]
    if isinstance(coords[0], list) and len(coords) == 1 and isinstance(coords[0][0], list):
        coords = coords[0]
    try:
        poly = Polygon(coords)
        return poly if poly.is_valid else None
    except Exception as e:
        logger.error(f"❌ Error al crear polígono: {e}")
        return None

def create_roi_validator(include_coords, exclude_coords_list):
    include_poly = normalize_polygon(include_coords)
    exclude_polys = [normalize_polygon(excl) for excl in exclude_coords_list]
    exclude_polys = [p for p in exclude_polys if p]

    if not include_poly:
        raise ValueError("Polígono 'include' inválido o vacío")

    def is_inside(cx, cy):
        pt = Point(cx, cy)
        if not include_poly.contains(pt):
            return False
        return not any(excl.contains(pt) for excl in exclude_polys if excl)
    return is_inside

# --- Clasificación robusta de patente ---
PLATE_KEYWORDS = {"patent", "plate", "patente", "chapa"}

def is_plate_class(name: str) -> bool:
    if not isinstance(name, str) or not name.strip():
        return False
    clean = re.sub(r"[^a-z0-9]", "", name.lower())
    return any(kw in clean for kw in PLATE_KEYWORDS)

# --- Estado de procesamiento ---
def get_processed_sources():
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT DISTINCT file FROM objects WHERE processed = TRUE")
                return {row[0] for row in cur.fetchall()}
    except Exception as e:
        logger.error(f"⚠️  Error leyendo fuentes procesadas: {e}")
        return set()

def process_video_night(cam_id, cap, video_start, basename, roi_validate, night_config):
    fps = cap.get(cv2.CAP_PROP_FPS) or 10.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    # Procesar 4 frames por segundo para mayor velocidad (igual que el modo día optimizado)
    target_fps = 4.0
    step = max(1, int(fps / target_fps))
    
    conn = get_db_connection()
    cursor = conn.cursor()
    
    frame_idx = 0
    detections_sent = 0
    total_found = 0
    
    logger.info(f"🌙 [NIGHT] Procesando {basename} - Paso: {step} frames")

    try:
        while frame_idx < total_frames:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ret, frame = cap.read()
            if not ret: break
            
            results = vehicle_model_m.predict(frame, classes=list(VEHICLE_CLASSES), conf=YOLO_CONF_NIGHT, verbose=False)
            if results and len(results[0].boxes) > 0:
                for box in results[0].boxes:
                    x1, y1, x2, y2 = map(int, box.xyxy[0].cpu().numpy())
                    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                    if not roi_validate(cx, cy): continue
                    
                    # Crop con margen MUY amplio (100%) para dar máximo contexto del entorno
                    ph, pw = frame.shape[:2]
                    box_w, box_h = x2 - x1, y2 - y1
                    pad_w, pad_h = int(box_w * 1.0), int(box_h * 1.0)
                    
                    mx1, my1 = max(0, x1 - pad_w), max(0, y1 - pad_h)
                    mx2, my2 = min(pw, x2 + pad_w), min(ph, y2 + pad_h)
                    crop = frame[my1:my2, mx1:mx2]
                    
                    success, buffer = cv2.imencode('.jpg', crop, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                    if not success: continue
                    img_bytes = buffer.tobytes()
                    
                    ts_actual = video_start + timedelta(seconds=frame_idx/fps)
                    
                    # Generar thumbnail para el dashboard
                    thumb_data = None
                    try:
                        nparr_crop = np.frombuffer(img_bytes, np.uint8)
                        img_crop = cv2.imdecode(nparr_crop, cv2.IMREAD_COLOR)
                        if img_crop is not None:
                            h_c, w_c = img_crop.shape[:2]
                            scale = 150 / max(h_c, w_c)
                            if scale < 1:
                                nw, nh = max(1, int(w_c * scale)), max(1, int(h_c * scale))
                                img_thumb = cv2.resize(img_crop, (nw, nh), interpolation=cv2.INTER_AREA)
                                _, buf_t = cv2.imencode('.jpg', img_thumb, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                                thumb_data = buf_t.tobytes()
                    except Exception as e:
                        logger.error(f"⚠️ Error generando thumbnail nocturno: {e}")
                        thumb_data = img_bytes # Fallback
                    if thumb_data is None:
                        thumb_data = img_bytes

                    # Guardar a DB optimizada (Raw detections)
                    cursor.execute('INSERT INTO night_detections (timestamp, obj_type, img_data) VALUES (%s, %s, %s)', 
                                   (ts_actual, 'vehiculo', img_bytes))
                    
                    # REGISTRAR COMO EVENTO (Para Dashboard)
                    # Usamos un track_id basado en timestamp negativo para identificar origen "Auto-Night"
                    track_id_night = int(ts_actual.timestamp() * -1)
                    cursor.execute("""
                        INSERT INTO events (
                            track_id, camera_id, has_escalera, direccion, 
                            img_auto, img_patente, img_auto_thumb, patente_norm, patente_is_valid, event_timestamp
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (track_id) DO NOTHING
                    """, (track_id_night, cam_id, False, 'IN', img_bytes, img_bytes, thumb_data, 'NOCTURNO', True, ts_actual))
                    
                    total_found += 1
                    logger.info(f"✨ [NIGHT] Vehículo detectado en {basename} a las {ts_actual.strftime('%H:%M:%S')}")
                    
                    # Alerta email (limitada a 1 por video para evitar saturar)
                    if detections_sent < 1:
                        send_night_alert_email(img_bytes, ts_actual.strftime("%H:%M:%S"), night_config.get('emails'))
                        detections_sent += 1
                    
                    # SALTO DE TIEMPO: Si detectamos un vehículo, saltamos 3 segundos 
                    # para no registrar 50 veces el mismo auto pasando lento.
                    frame_idx += int(fps * 3)
                    break 

            frame_idx += step
            
        # Marcar video como procesado en la tabla estándar
        cursor.execute("""
            INSERT INTO objects (
                camera_id, file, video_timestamp, frame, track_id, 
                class_name, centroid_x, centroid_y, width, height, 
                aspect_ratio, pixels, processed
            ) VALUES (%s, %s, %s, 0, 0, 'NIGHT_BATCH', 0, 0, 0, 0, 0.0, 0, TRUE)
        """, (cam_id, basename, video_start))
        conn.commit()
        logger.info(f"🌙 [NIGHT] Finalizado {basename}. Detecciones: {total_found}")
    except Exception as e:
        logger.error(f"💥 Error loop nocturno: {e}")
        conn.rollback()
    finally:
        cursor.close()
        conn.close()

# --- Procesamiento de video ---
def process_video(cam_id, cam_name, src_path, roi_validate):
    logger.info(f"🎬 Procesando video: {src_path} (cámara {cam_id})")

    cap = create_video_capture(src_path)
    if cap is None:
        # → Ya falló apertura o primer frame. Registrar error y salir.
        basename = os.path.basename(src_path)
        return

    ret, first_frame = cap.read()
    if not ret:
        cap.release()
        logger.warning(f"⚠️  No se pudo leer el primer frame: {src_path}")
        basename = os.path.basename(src_path)

        # Extraer timestamp desde nombre: CAP_CAM16_20250405_143022.mp4
        ts_match = re.search(r'CAP_CAM\d+_(\d{8})_(\d{6})\.mp4', basename)
        if ts_match:
            date_part, time_part = ts_match.groups()
            try:
                year = int(date_part[:4])
                month = int(date_part[4:6])
                day = int(date_part[6:8])
                hour = int(time_part[:2])
                minute = int(time_part[2:4])
                second = int(time_part[4:6])
                video_start = datetime(year, month, day, hour, minute, second)
            except (ValueError, IndexError):
                video_start = datetime.utcnow().replace(microsecond=0)
        else:
            video_start = datetime.utcnow().replace(microsecond=0)

        # Registrar error en DB
        try:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO objects (
                            camera_id, file, video_timestamp, frame,
                            track_id, class_name, data, centroid_x, centroid_y,
                            width, height, aspect_ratio, pixels, processed
                        ) VALUES (%s, %s, %s, 0, 0, 'ERROR_READ', NULL, 0, 0, 0, 0, 0.0, 0, FALSE)
                        ON CONFLICT DO NOTHING
                    """, (cam_id, basename, video_start))
                    conn.commit()
        except Exception as db_err:
            logger.error(f"⚠️  Error al registrar fallo en DB: {db_err}")
        return

    basename = os.path.basename(src_path)
    ts_match = re.search(r'CAP_CAM\d+_(\d{8})_(\d{6})\.mp4', basename)
    if ts_match:
        date_part, time_part = ts_match.groups()
        try:
            year = int(date_part[:4])
            month = int(date_part[4:6])
            day = int(date_part[6:8])
            hour = int(time_part[:2])
            minute = int(time_part[2:4])
            second = int(time_part[4:6])
            video_start = datetime(year, month, day, hour, minute, second)
        except (ValueError, IndexError):
            video_start = datetime.utcnow().replace(microsecond=0)
    else:
        video_start = datetime.utcnow().replace(microsecond=0)

    # --- INYECCIÓN MODO NOCTURNO ---
    night_config = get_night_config()
    if is_night_time(video_start, night_config):
        process_video_night(cam_id, cap, video_start, basename, roi_validate, night_config)
        return
    # -------------------------------

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    # Frames skipping: procesar a 4 FPS
    target_fps = 4.0
    step = max(1, int(fps / target_fps))
    frame_idx = 0

    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        FRAME_LOG = 50
        logger.info(f"▶️  Iniciando procesamiento (Day Mode) - Step: {step} frames (~4 FPS)")

        while frame_idx < total_frames:
            if step > 1:
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            
            ret, frame = cap.read()
            if not ret:
                break
            
            # El tiempo real del frame basado en su índice original
            frame_time = video_start + timedelta(seconds=frame_idx / fps)

            # --- CORRECCIÓN: INCREMENTAR SIEMPRE EL ÍNDICE ---
            current_frame_idx = frame_idx
            frame_idx += step
            # ---------------------------------------------

            v_results = vehicle_model.track(
                frame, persist=True, conf=YOLO_CONF_VEHICLE, verbose=False,
                classes=list(VEHICLE_CLASSES),
                tracker="bytetrack.yaml"
            )
            if not v_results or v_results[0].boxes.id is None:
                del frame
                continue

            v_boxes = v_results[0].boxes
            v_cls   = v_boxes.cls.cpu().numpy()
            v_ids   = v_boxes.id.cpu().numpy()
            v_xyxy  = v_boxes.xyxy.cpu().numpy()
            v_conf = v_boxes.conf.cpu().numpy()

            for i, cls in enumerate(v_cls):
                if int(cls) not in VEHICLE_CLASSES:
                    continue
                conf = float(v_conf[i])
                x1, y1, x2, y2 = map(int, v_xyxy[i])
                cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                if not roi_validate(cx, cy):
                    continue

                yolo_track_id = int(v_ids[i])
                track_id_custom = yolo_track_id 

                vehicle_crop = frame[y1:y2, x1:x2]
                if vehicle_crop.size == 0:
                    continue

                p_results = parts_model.predict(vehicle_crop, conf=YOLO_CONF_PLATE, verbose=False)
                if not p_results or p_results[0].boxes is None:
                    continue

                for part_box in p_results[0].boxes:
                    px1, py1, px2, py2 = map(int, part_box.xyxy[0].cpu().numpy())
                    p_cls_id  = int(part_box.cls[0].cpu().numpy())
                    part_class = parts_model.names[p_cls_id]
                    p_conf = float(part_box.conf[0].cpu().numpy())

                    # Coordenadas absolutas iniciales (tight crop)
                    abs_x1, abs_y1 = x1 + px1, y1 + py1
                    abs_x2, abs_y2 = x1 + px2, y1 + py2

                    # --- MODIFICACION DE CONTEXTO ---
                    # Agregar padding masivo (100%) para ver todo el entorno y contexto
                    if part_class in ['autoconescalera', 'autosinescalera']:
                        padding_pct = 1.0
                        
                        box_w = abs_x2 - abs_x1
                        box_h = abs_y2 - abs_y1
                        
                        pad_w = int(box_w * padding_pct)
                        pad_h = int(box_h * padding_pct)
                        
                        # Expandir respetando límites del frame
                        abs_x1 = max(0, abs_x1 - pad_w)
                        abs_y1 = max(0, abs_y1 - pad_h)
                        abs_x2 = min(frame.shape[1], abs_x2 + pad_w)
                        abs_y2 = min(frame.shape[0], abs_y2 + pad_h)
                    # --------------------------------

                    pcx, pcy = (abs_x1 + abs_x2) / 2, (abs_y1 + abs_y2) / 2
                    if not roi_validate(pcx, pcy):
                        continue

                    part_crop = frame[abs_y1:abs_y2, abs_x1:abs_x2]
                    h, w = part_crop.shape[:2]
                    if h <= 0 or w <= 0:
                        continue
                    aspect_ratio = w / h
                    pixels = w * h

                    success, buffer = cv2.imencode('.jpg', part_crop, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
                    if not success:
                        logger.warning("⚠️  Falló imencode de recorte")
                        continue
                    crop_data = buffer.tobytes()

                    cursor.execute('''
                        INSERT INTO objects (
                            camera_id, file, video_timestamp, frame,
                            track_id, class_name, confidence, data,
                            centroid_x, centroid_y,
                            width, height, aspect_ratio, pixels, processed
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT DO NOTHING
                    ''', (
                        cam_id,
                        basename,
                        video_start,
                        current_frame_idx,
                        track_id_custom,
                        part_class,
                        p_conf,
                        crop_data,
                        pcx,
                        pcy,
                        w,
                        h,
                        aspect_ratio,
                        pixels,
                        False  # processed = FALSE (para que OCR lo levante)
                    ))

                    if is_plate_class(part_class):
                        logger.info(f"✅ Patente detectada (track {track_id_custom}) en frame {current_frame_idx}")

            del frame

        # Marcar video como procesado en la tabla estándar
        cursor.execute("""
            INSERT INTO objects (
                camera_id, file, video_timestamp, frame, track_id, 
                class_name, centroid_x, centroid_y, width, height, 
                aspect_ratio, pixels, processed
            ) VALUES (%s, %s, %s, 0, 0, 'DAY_BATCH', 0, 0, 0, 0, 0.0, 0, TRUE)
        """, (cam_id, basename, video_start))


        # Commit y notify
        # Commit con NOTIFY dentro de la misma transacción
        cursor.execute("NOTIFY objects_done;")
        conn.commit()
        logger.info("🔔 Emitido y commiteado NOTIFY objects_done")

    except Exception as e:
        logger.error(f"💥 Error durante procesamiento de {src_path}: {e}", exc_info=True)
        if conn:
            conn.rollback()
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        cap.release()
        del first_frame

    # --- Limpieza post-procesamiento ---
    basename = os.path.basename(src_path)

    #remote_deleted = delete_remote_file(cam_id, basename) if ssh_enabled else False

    local_deleted = False
    try:
        os.remove(src_path)
        local_deleted = True
        logger.info(f"🗑️  Archivo local borrado: {basename}")
    except Exception as e:
        logger.error(f"❌ No se pudo borrar local {basename}: {e}")

    if local_deleted:
        logger.warning(f"🧹 Solo local borrado: {basename}")


def create_video_capture(source: str):
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        logger.error(f"❌ No se pudo abrir el video: {source}")
        return None
    
    # Chequeo adicional: leer primer frame
    ret, _ = cap.read()
    if not ret:
        logger.error(f"❌ Primer frame ilegible (¿archivo truncado?): {source}")
        cap.release()
        return None

    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)  # volver al inicio si ya leíste un frame
    return cap


# --- Servicio principal ---
def main_service():
    config_path = "/srv/objects/config/cameras.yaml"
    if not os.path.isfile(config_path):
        logger.critical(f"❌ Archivo de cámaras no encontrado: {config_path}")
        sys.exit(1)

    with open(config_path) as f:
        config = yaml.safe_load(f)

    logger.info("✅ Servicio objects_tracker iniciado (bajo RAM)")
    logger.info("-" * 60)

    while True:
        logger.info("🔍 Escaneando nuevos videos...")
        try:
            processed = get_processed_sources()
        except Exception as e:
            logger.error(f"⚠️  Error al obtener lista de procesados: {e}")
            time.sleep(CHECK_INTERVAL)
            continue

        any_new = False
        for cam in config.get("camaras", []):
            cam_id = cam.get("id")
            cam_name = cam.get("nombre", f"Cam {cam_id}")
            fuente = cam.get("fuente")
            if not cam_id or not fuente:
                logger.warning(f"⚠️  Cámara sin 'id' o 'fuente': {cam}")
                continue

            logger.debug(f"🔍 Cámara {cam_id} ({cam_name}): revisando {fuente}")
            if not os.path.isdir(fuente):
                logger.warning(f"⚠️  Carpeta no existe: {fuente}")
                continue

            try:
                roi_val = create_roi_validator(cam["roi"]["include"], cam["roi"]["exclude"])
            except Exception as e:
                logger.error(f"❌ ROI inválido cámara {cam_id} ({cam_name}): {e}")
                continue

            try:
                videos = sorted(glob.glob(os.path.join(fuente, "*.mp4")), reverse=True)
                nuevos = [v for v in videos if os.path.basename(v) not in processed]
            except Exception as e:
                logger.error(f"⚠️  Error escaneando {fuente}: {e}")
                continue

            if not nuevos:
                continue

            any_new = True
            logger.info(f"📁 Cámara {cam_id}: {len(nuevos)} nuevos videos")
            for v in nuevos:
                try:
                    process_video(cam_id, cam_name, v, roi_val)
                except Exception as e:
                    logger.error(f"💥 Falló procesamiento de {v}: {e}", exc_info=True)

        if not any_new:
            logger.debug("😴 No hay nuevos videos.")

        time.sleep(CHECK_INTERVAL)

# --- Arranque ---
if __name__ == "__main__":
    logger.info("🧠 Cargando modelos YOLO...")

    try:
        vehicle_model = YOLO(VEHICLE_MODEL_PATH)
        vehicle_model_m = YOLO(VEHICLE_MODEL_M_PATH) if os.path.exists(VEHICLE_MODEL_M_PATH) else YOLO("yolov8m.pt")
        parts_model   = YOLO(PARTS_MODEL_PATH)
        logger.info("✅ Modelos cargados.")
    except Exception as e:
        logger.critical(f"❌ Error al cargar modelos: {e}", exc_info=True)
        sys.exit(1)

    try:
        main_service()
    except KeyboardInterrupt:
        logger.info("\n🛑 Servicio detenido por usuario.")
    except Exception as e:
        logger.critical(f"💥 Error crítico no manejado: {e}", exc_info=True)
        sys.exit(1)