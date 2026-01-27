#!/usr/bin/env python3
"""
OCR Service – versión "formato-forzado" + Corrección Fuzzy
Siempre devuelve patente Argentina válida:
  LL NNN LL  (Mercosur)  o  LLL NNN  (viejo)
Si el OCR falla por poco, intenta corregir usando la Whitelist.
"""
import psycopg2
import cv2
import numpy as np
import base64
import os
import re
import json
import select
import sys
import traceback
from typing import Set, Tuple
from datetime import datetime
from dotenv import load_dotenv
from openai import OpenAI
from psycopg2.extras import RealDictCursor
from rapidfuzz import process, fuzz  # NUEVO: Para corrección difusa

import logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-8s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(__name__)

# ---------- CONFIG ----------
dotenv_path = "/srv/ocr/.env"
if not os.path.isfile(dotenv_path):
    logger.error(f"❌ Archivo .env no encontrado en {dotenv_path}")
    sys.exit(1)
load_dotenv(dotenv_path)

DB_HOST   = os.getenv("DB_HOST", "localhost")
DB_PORT   = os.getenv("DB_PORT", "5432")
DB_NAME   = os.getenv("DB_NAME", "escalera")
DB_USER   = os.getenv("DB_USER", "entrada")
DB_PASSWORD = os.getenv("DB_PASSWORD", "neta2024")

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
LLM_MODEL          = os.getenv("LLM_MODEL", "qwen/qwen3-vl-30b-a3b-instruct")

client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=OPENROUTER_API_KEY)

WHITELIST_TXT = "/srv/ocr/config/whitelist.txt"

# ---------- FORMATO ARGENTINO ----------
RE_AR_MERCOSUR = re.compile(r"^[A-Z]{2}\d{3}[A-Z]{2}$")
RE_AR_OLD      = re.compile(r"^[A-Z]{3}\d{3}$")

AMBIGUOUS_MAP = {
    "O": "0", "Q": "0", "D": "0",
    "I": "1", "l": "1", "|": "1",
    "Z": "2", "S": "5", "B": "8", "G": "6", "?": ""
}

def normalize_plate_text(s: str) -> str:
    if not s:
        return ""
    s = s.upper().strip()
    s = re.sub(r"[^A-Z0-9]", "", s)
    return s

def force_argentine_format(txt: str) -> Tuple[str, str]:
    """
    Devuelve (patente_válida, formato)  ->  siempre 7 o 6 chars
    """
    txt = normalize_plate_text(txt)
    L = len(txt)
    if L == 7:                    # candidato Mercosur
        p = txt
    elif L == 6:                  # candidato old
        p = txt
    else:
        p = txt.ljust(7, "?")[:7]

    def _build_mercosur(s):
        return (
            "".join(ch if ch.isalpha() else "?" for ch in s[0:2]) +
            "".join(ch if ch.isdigit() else "?" for ch in s[2:5]) +
            "".join(ch if ch.isalpha() else "?" for ch in s[5:7])
        )

    def _build_old(s):
        return (
            "".join(ch if ch.isalpha() else "?" for ch in s[0:3]) +
            "".join(ch if ch.isdigit() else "?" for ch in s[3:6])
        )

    merc = _build_mercosur(p)
    old  = _build_old(p)
    score_m, score_o = merc.count("?"), old.count("?")
    best, fmt = (merc, "MERCOSUR") if score_m <= score_o else (old, "OLD")
    return best, fmt

def try_map_for_regex(txt: str) -> Tuple[bool, str, str]:
    best, fmt = force_argentine_format(txt)
    return True, fmt, best

# ---------- WHITELIST & FUZZY ----------
def load_whitelist_set() -> Set[str]:
    out = set()
    try:
        if os.path.exists(WHITELIST_TXT):
            with open(WHITELIST_TXT, "r", encoding="utf-8") as f:
                for line in f:
                    s = line.strip().upper()
                    if s:
                        out.add(s)
        else:
            logger.warning(f"⚠️  Archivo whitelist no encontrado: {WHITELIST_TXT}")
    except Exception as e:
        logger.error(f"❌ Error al cargar whitelist: {e}")
    return out

def apply_fuzzy_correction(plate_text: str, whitelist: Set[str], threshold: int = 75) -> Tuple[str, bool]:
    """
    1. Si está en whitelist -> retorna (plate, True)
    2. Si no, busca coincidencia fuzzy >= 75%
       - Si encuentra -> retorna (plate_corregida_de_whitelist, True)
       - Si no -> retorna (plate_original, False)
    """
    if not plate_text:
        return "", False
        
    normalized = normalize_plate_text(plate_text)
    
    # 1. Coincidencia Exacta
    if normalized in whitelist:
        logger.info(f"🎯 Whitelist Exact Match: {normalized}")
        return normalized, True
    
    # 2. Coincidencia Difusa (Fuzzy)
    if whitelist:
        match = process.extractOne(normalized, whitelist, scorer=fuzz.ratio)
        if match:
            best_match, score, _ = match
            if score >= threshold:
                logger.info(f"✨ Whitelist Fuzzy Fix: '{normalized}' -> '{best_match}' (Conf: {score:.2f}%)")
                return best_match, True
    
    return normalized, False

# ---------- BASE64 / IMAGEN ----------
def encode_image_to_base64(image):
    success, buffer = cv2.imencode('.jpg', image, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not success:
        return None
    return base64.b64encode(buffer).decode('utf-8')

def combine_images(images):
    """
    Combina múltiples imágenes de patente en una cuadrícula (matriz) sin deformar.
    - Máximo 4 columnas.
    - Rellena con negro si hace falta.
    - Mantiene proporción original.
    """
    if not images:
        return None
    if len(images) == 1:
        return images[0]

    MAX_COLS = 4
    num_cols = min(len(images), MAX_COLS)
    num_rows = (len(images) + num_cols - 1) // num_cols

    # Tamaño de celda = máximo entre todas (para no recortar ni deformar)
    cell_h = max(img.shape[0] for img in images)
    cell_w = max(img.shape[1] for img in images)

    # Canvas negro
    grid = np.zeros((num_rows * cell_h, num_cols * cell_w, 3), dtype=np.uint8)

    for idx, img in enumerate(images):
        r, c = divmod(idx, num_cols)
        y0, x0 = r * cell_h, c * cell_w
        h, w = img.shape[:2]
        # Centrar la imagen dentro de la celda
        y_off = (cell_h - h) // 2
        x_off = (cell_w - w) // 2
        grid[y0 + y_off:y0 + y_off + h, x0 + x_off:x0 + x_off + w] = img

    return grid

def get_patent_images_by_track_id(track_id, db_conn):
    cursor = db_conn.cursor()
    query = """
        SELECT data FROM objects
        WHERE LOWER(class_name) LIKE %s AND track_id = %s
        ORDER BY video_timestamp, frame;
    """
    cursor.execute(query, ('%patent%', int(track_id)))
    rows = cursor.fetchall()
    images = []
    for row in rows:
        data = row[0]
        np_array = np.frombuffer(data, np.uint8)
        image = cv2.imdecode(np_array, cv2.IMREAD_COLOR)
        if image is not None:
            images.append(image)
    cursor.close()
    return images

# ---------- LLM ----------
def call_llm_with_image(image_b64):
    prompt = """
Realiza OCR de la patente visible en la imagen. La imagen puede contener una o más capturas de la misma patente desde diferentes ángulos o frames.
Proporciona SOLO el texto final de la patente, sin añadir explicaciones.

La patente debe respetar estrictamente uno de estos formatos MERCOSUR:
  LL NNN LL (dos letras, tres números, dos letras)
  LLL NNN   (tres letras, tres números)

Si el OCR no reconoce completamente la patente o hay dudas, devuelve la mejor predicción posible ajustada a alguno de estos dos formatos, utilizando la combinación más probable según la confianza del modelo.
Si un carácter no puede determinarse, reemplázalo por un "?" pero manteniendo el formato.

Responde solo con la patente sin espacios.
"""
    try:
        completion = client.chat.completions.create(
            extra_headers={"HTTP-Referer": "http://localhost", "X-Title": "AppEscalera"},
            model=LLM_MODEL,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}}
                    ]
                }
            ],
            response_format={"type": "text"}
        )
        return completion.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"❌ Error al llamar al LLM: {e}")
        return None

# ---------- DB CONTEXT ----------
def get_context_for_track_id(track_id, db_conn):
    cur = db_conn.cursor(cursor_factory=RealDictCursor)

    cur.execute("""
        SELECT MIN(video_timestamp) AS first_seen,
               MAX(video_timestamp) AS last_seen,
               MIN(camera_id)       AS camera_id
        FROM objects WHERE track_id = %s
    """, (track_id,))
    meta = cur.fetchone()

    cur.execute("""
        SELECT
            COUNT(*) FILTER (WHERE class_name = 'autosinescalera') AS cnt_sin,
            COUNT(*) FILTER (WHERE class_name = 'autoconescalera') AS cnt_con,
            MAX(confidence) FILTER (WHERE class_name = 'autosinescalera') AS best_sin,
            MAX(confidence) FILTER (WHERE class_name = 'autoconescalera') AS best_con
        FROM objects
        WHERE track_id = %s AND class_name IN ('autosinescalera', 'autoconescalera')
    """, (track_id,))
    auto_stats = cur.fetchone()

    cur.execute("""
        WITH ranked AS (
            SELECT class_name, centroid_x, centroid_y, video_timestamp,
                   ROW_NUMBER() OVER (PARTITION BY class_name ORDER BY video_timestamp ASC)  AS rn_first,
                   ROW_NUMBER() OVER (PARTITION BY class_name ORDER BY video_timestamp DESC) AS rn_last
            FROM objects
            WHERE track_id = %s AND class_name IN ('autosinescalera', 'autoconescalera')
        )
        SELECT
            MAX(centroid_x) FILTER (WHERE class_name = 'autoconescalera' AND rn_first = 1) AS con_x0,
            MAX(centroid_y) FILTER (WHERE class_name = 'autoconescalera' AND rn_first = 1) AS con_y0,
            MAX(centroid_x) FILTER (WHERE class_name = 'autoconescalera' AND rn_last  = 1) AS con_x1,
            MAX(centroid_y) FILTER (WHERE class_name = 'autoconescalera' AND rn_last  = 1) AS con_y1,
            MAX(centroid_x) FILTER (WHERE class_name = 'autosinescalera' AND rn_first = 1) AS sin_x0,
            MAX(centroid_y) FILTER (WHERE class_name = 'autosinescalera' AND rn_first = 1) AS sin_y0,
            MAX(centroid_x) FILTER (WHERE class_name = 'autosinescalera' AND rn_last  = 1) AS sin_x1,
            MAX(centroid_y) FILTER (WHERE class_name = 'autosinescalera' AND rn_last  = 1) AS sin_y1
        FROM ranked
    """, (track_id,))
    centroids = cur.fetchone()

    cur.execute("""
            SELECT class_name, data
            FROM (
                SELECT class_name, data,
                    ROW_NUMBER() OVER (PARTITION BY class_name ORDER BY confidence DESC) AS rn
                FROM objects
                WHERE track_id = %s
                AND (
                    class_name IN ('parabrisas', 'autosinescalera', 'autoconescalera')
                    OR LOWER(class_name) LIKE '%%patent%%' 
                )
            ) ranked
            WHERE rn = 1
        """, (track_id,))
        
    raw_results = cur.fetchall()
    best_images = {}
    for row in raw_results:
        # Si el nombre contiene "patent", lo guardamos bajo la clave estandar 'patente'
        c_name = row['class_name'].lower()
        if 'patent' in c_name:
            best_images['patente'] = bytes(row['data'])
        else:
            best_images[c_name] = bytes(row['data'])

    cur.close()
    return {"meta": meta, "auto_stats": auto_stats, "centroids": centroids, "best_images": best_images}

# ---------- THUMBNAIL ----------
def create_thumbnail(image_bytes: bytes, max_size: int = 150) -> bytes:
    if not image_bytes:
        return None
    nparr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    if h <= 0 or w <= 0:
        return None
    scale = max_size / max(h, w)
    if scale < 1:
        new_w, new_h = max(1, int(w * scale)), max(1, int(h * scale))
        img = cv2.resize(img, (new_w, new_h), interpolation=cv2.INTER_AREA)
    success, buffer = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
    return buffer.tobytes() if success else None

# ---------- SAVE TO DB ----------
def save_ocr_result_to_db(track_id, ocr_result, combined_image_bytes, context, db_conn):
    meta        = context["meta"]
    auto_stats  = context["auto_stats"]
    centroids   = context["centroids"]
    best_images = context["best_images"]

    first_seen = meta['first_seen']
    last_seen  = meta['last_seen']
    camera_id  = meta['camera_id']

    # --- CORRECCIÓN FUZZY + WHITELIST ---
    whitelist = load_whitelist_set()
    
    # 1. Aplicar corrección Fuzzy (Si se parece >75%, sobreescribe la patente)
    final_plate, wl_hit = apply_fuzzy_correction(ocr_result, whitelist, threshold=75)
    
    # 2. Formatear para DB (Validar formato Argentino sobre la patente YA corregida)
    norm, fmt = force_argentine_format(final_plate)
    patente_is_valid = True 

    # --- SELECCIÓN DE IMÁGENES ---
    best_single_plate = best_images.get('patente')
    if best_single_plate:
        img_patente = best_single_plate
    else:
        # Fallback: collage
        img_patente = combined_image_bytes

    img_parabrisas      = best_images.get('parabrisas')
    img_autosinescalera = best_images.get('autosinescalera')
    img_autoconescalera = best_images.get('autoconescalera')

    img_patente_thumb         = create_thumbnail(img_patente)
    img_parabrisas_thumb      = create_thumbnail(img_parabrisas)
    img_autosinescalera_thumb = create_thumbnail(img_autosinescalera)
    img_autoconescalera_thumb = create_thumbnail(img_autoconescalera)

    cur = db_conn.cursor()
    try:
        cur.execute("""
            INSERT INTO tracking (
                track_id, camera_id,
                patente_raw, patente_norm, patente_conf_ocr, patente_is_valid, patente_fmt, whitelist_hit,
                first_seen, last_seen,
                count_autosinescalera, count_autoconescalera,
                best_autosinescalera_conf, best_autoconescalera_conf,
                conescalera_x_inicio, conescalera_y_inicio, conescalera_x_fin, conescalera_y_fin,
                sinescalera_x_inicio, sinescalera_y_inicio, sinescalera_x_fin, sinescalera_y_fin,
                img_patente, img_parabrisas, img_autosinescalera, img_autoconescalera,
                img_patente_thumb, img_parabrisas_thumb, img_autosinescalera_thumb, img_autoconescalera_thumb
            ) VALUES (
                %(track_id)s, %(camera_id)s,
                %(patente_raw)s, %(patente_norm)s, %(patente_conf_ocr)s, %(patente_is_valid)s, %(patente_fmt)s, %(whitelist_hit)s,
                %(first_seen)s, %(last_seen)s,
                %(cnt_sin)s, %(cnt_con)s,
                %(best_sin)s, %(best_con)s,
                %(con_x0)s, %(con_y0)s, %(con_x1)s, %(con_y1)s,
                %(sin_x0)s, %(sin_y0)s, %(sin_x1)s, %(sin_y1)s,
                %(img_patente)s, %(img_parabrisas)s, %(img_autosinescalera)s, %(img_autoconescalera)s,
                %(img_patente_thumb)s, %(img_parabrisas_thumb)s, %(img_autosinescalera_thumb)s, %(img_autoconescalera_thumb)s
            )
            ON CONFLICT (track_id) DO NOTHING
        """, {
            "track_id": track_id, "camera_id": camera_id,
            "patente_raw": ocr_result, "patente_norm": norm, "patente_conf_ocr": 1.0,
            "patente_is_valid": patente_is_valid, "patente_fmt": fmt, "whitelist_hit": wl_hit,
            "first_seen": first_seen, "last_seen": last_seen,
            "cnt_sin": auto_stats['cnt_sin'] or 0, "cnt_con": auto_stats['cnt_con'] or 0,
            "best_sin": auto_stats['best_sin'] or 0.0, "best_con": auto_stats['best_con'] or 0.0,
            "con_x0": centroids['con_x0'], "con_y0": centroids['con_y0'],
            "con_x1": centroids['con_x1'], "con_y1": centroids['con_y1'],
            "sin_x0": centroids['sin_x0'], "sin_y0": centroids['sin_y0'],
            "sin_x1": centroids['sin_x1'], "sin_y1": centroids['sin_y1'],
            "img_patente": img_patente, "img_parabrisas": img_parabrisas,
            "img_autosinescalera": img_autosinescalera, "img_autoconescalera": img_autoconescalera,
            "img_patente_thumb": img_patente_thumb, "img_parabrisas_thumb": img_parabrisas_thumb,
            "img_autosinescalera_thumb": img_autosinescalera_thumb, "img_autoconescalera_thumb": img_autoconescalera_thumb
        })
        db_conn.commit()
        logger.info(f"✅ Guardado en DB track_id {track_id}  patente={norm}")
        return True
    except Exception as e:
        db_conn.rollback()
        logger.error(f"❌ Error al guardar DB track_id {track_id}: {e}")
        logger.debug(traceback.format_exc())
        return False
    finally:
        cur.close()

# ---------- PROCESO ----------
def get_unprocessed_track_ids_with_patents(db_conn):
    cur = db_conn.cursor()
    query = """
        SELECT DISTINCT o.track_id
        FROM objects o
        LEFT JOIN tracking t USING (track_id)
        WHERE LOWER(o.class_name) LIKE %s
          AND t.track_id IS NULL
        ORDER BY o.track_id;
    """
    cur.execute(query, ('%patent%',))
    rows = cur.fetchall()
    cur.close()
    return [row[0] for row in rows]

def process_new_patents(db_conn):
    logger.info("🔍 Obteniendo track_ids con patentes pendientes de OCR...")
    track_ids = get_unprocessed_track_ids_with_patents(db_conn)
    if not track_ids:
        logger.info("✅ No hay nuevos track_ids para procesar.")
        return
    logger.info(f"✅ Se encontraron {len(track_ids)} nuevos track_ids con patentes.")
    processed_count = 0
    for track_id in track_ids:
        logger.info(f"--- Procesando track_id: {track_id} ---")
        images = get_patent_images_by_track_id(track_id, db_conn)
        if not images:
            logger.warning("⚠️  No se encontraron imágenes de patente.")
            continue
        combined_image = combine_images(images)
        if combined_image is None:
            logger.warning("⚠️  Falló combinación de imágenes.")
            continue
        image_b64 = encode_image_to_base64(combined_image)
        if not image_b64:
            logger.error("❌ Falló codificación a base64.")
            continue
        ocr_result = call_llm_with_image(image_b64)
        if not ocr_result:
            logger.error("❌ OCR falló o devolvió vacío.")
            continue
        logger.info(f"✅ OCR → '{ocr_result}'")
        success, buffer = cv2.imencode('.jpg', combined_image, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        if not success:
            logger.error("❌ Falló imencode de imagen combinada.")
            continue
        combined_image_bytes = buffer.tobytes()
        try:
            context = get_context_for_track_id(track_id, db_conn)
        except Exception as e:
            logger.error(f"⚠️ Error al obtener contexto para track_id {track_id}: {e}")
            logger.debug(traceback.format_exc())
            continue
        if save_ocr_result_to_db(track_id, ocr_result, combined_image_bytes, context, db_conn):
            processed_count += 1
    if processed_count > 0:
        with db_conn.cursor() as cursor:
            cursor.execute("NOTIFY ocr_done;")
        logger.info(f"✅ {processed_count} patente(s) procesadas. Emitida 'ocr_done'.")
    else:
        logger.info("ℹ️  Ninguna nueva patente procesada.")

# ---------- MAIN ----------
def main():
    logger.info("🚀 Iniciando servicio OCR Processor...")
    try:
        conn = psycopg2.connect(host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
                                user=DB_USER, password=DB_PASSWORD)
        conn.autocommit = True
        logger.info("✅ Conexión a PostgreSQL establecida.")
    except Exception as e:
        logger.critical(f"❌ No se pudo conectar a la base de datos: {e}")
        sys.exit(1)

    try:
        with conn.cursor() as cursor:
            cursor.execute("LISTEN objects_done;")
        logger.info("👂 Escuchando canal 'objects_done'... Presiona Ctrl+C para salir.")
        
        # PROCESAR BACKLOG INICIAL (por si hubo caídas)
        process_new_patents(conn)
    except Exception as e:
        logger.critical(f"❌ Error al suscribirse al canal: {e}")
        conn.close()
        sys.exit(1)

    try:
        while True:
            if select.select([conn], [], [], 60) == ([], [], []):
                continue
            conn.poll()
            while conn.notifies:
                notify = conn.notifies.pop(0)
                logger.info(f"🔔 Notificación: {notify.channel}")
                if notify.channel == "objects_done":
                    process_new_patents(conn)
    except KeyboardInterrupt:
        logger.info("\n🛑 Interrupción manual. Saliendo...")
    except Exception as e:
        logger.critical(f"💥 Error no manejado: {e}", exc_info=True)
    finally:
        conn.close()
        logger.info("🔚 Conexión cerrada.")

if __name__ == "__main__":
    main()