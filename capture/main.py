import os
import time
import subprocess
import threading
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
from dotenv import load_dotenv
import queue

load_dotenv()

# === Configuración desde .env o valores por defecto ===
NVR_USERNAME = os.getenv("NVR_USER", "entrada")
NVR_PASSWORD = os.getenv("NVR_PASS", "neta2024")
NVR_IP = os.getenv("NVR_IP", "192.168.30.17")
NVR_PORT = os.getenv("NVR_PORT", "554")

BASE_TMP = "/srv/capture/tmp"
BASE_OUTPUT = "/srv/capture/data"
CHANNELS = [16]
PARQUET_PATH = os.path.join("/srv/capture/data", "capture.parquet")

CLIP_DURATION_MIN = int(os.getenv("CLIP_DURATION_MIN", "1"))
DELAY_MIN = int(os.getenv("DELAY_MIN", "6"))  # se mantiene como fallback opcional
STREAMS_PER_CHANNEL = int(os.getenv("STREAMS_PER_CHANNEL", "3"))

# 🔑 Gap mínimo absoluto respecto al tiempo real (no se procesa nada dentro de este margen)
MIN_GAP_MINUTES = 4

TZ = ZoneInfo("America/Argentina/Buenos_Aires")

os.makedirs(BASE_OUTPUT, exist_ok=True)
os.makedirs(BASE_TMP, exist_ok=True)
parquet_lock = threading.Lock()


# === Funciones auxiliares ===
def resize_image_if_needed(image, max_width=512, max_height=512):
    """
    Redimensiona la imagen si supera las dimensiones máximas, manteniendo la relación de aspecto.
    (Nota: Esta función requiere cv2, asegúrate de tenerlo si se planea usar, 
     de lo contrario es código muerto pero se mantiene por compatibilidad).
    """
    try:
        import cv2
        h, w = image.shape[:2]
        if w <= max_width and h <= max_height:
            return image

        # Calcular la relación de aspecto
        aspect_ratio = w / h
        if aspect_ratio > 1:
            # Imagen más ancha que alta
            new_w = max_width
            new_h = int(max_width / aspect_ratio)
        else:
            # Imagen más alta que ancha
            new_h = max_height
            new_w = int(max_height * aspect_ratio)

        resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
        print(f"  [INFO] Imagen redimensionada de ({w}, {h}) a ({new_w}, {new_h})")
        return resized
    except ImportError:
        return image

def get_rtsp_url(channel, start_time, end_time):
    """Genera URL con starttime/endtime en formato YYYY_MM_DD_HH_MM_SS"""
    start_str = start_time.strftime("%Y_%m_%d_%H_%M_%S")
    end_str = end_time.strftime("%Y_%m_%d_%H_%M_%S")
    return (
        f"rtsp://{NVR_USERNAME}:{NVR_PASSWORD}@{NVR_IP}:{NVR_PORT}"
        f"/cam/playback?channel={channel}&starttime={start_str}&endtime={end_str}"
    )


def ensure_output_dir(channel):
    out_dir = os.path.join(BASE_OUTPUT, f"CAM{channel}")
    os.makedirs(out_dir, exist_ok=True)
    return out_dir


def get_last_timestamp_from_parquet():
    if not os.path.exists(PARQUET_PATH):
        return None
    try:
        df = pd.read_parquet(PARQUET_PATH)
        if df.empty or 'timestamp' not in df.columns:
            return None
        df['timestamp'] = pd.to_datetime(df['timestamp'], utc=False)
        last_ts = df['timestamp'].max()
        if pd.isna(last_ts):
            return None
        if isinstance(last_ts, pd.Timestamp):
            last_ts = last_ts.to_pydatetime()
        if last_ts.tzinfo is not None:
            last_ts = last_ts.astimezone(TZ).replace(tzinfo=None)
        return last_ts
    except Exception as e:
        print(f"⚠️ Error leyendo parquet: {e}")
        return None


def append_to_parquet(rows):
    with parquet_lock:
        df_new = pd.DataFrame(rows)
        df_new['timestamp'] = pd.to_datetime(df_new['timestamp'])
        if os.path.exists(PARQUET_PATH):
            existing_df = pd.read_parquet(PARQUET_PATH)
            existing_df['timestamp'] = pd.to_datetime(existing_df['timestamp'], utc=False)
            df = pd.concat([existing_df, df_new], ignore_index=True)
        else:
            df = df_new
        df.to_parquet(PARQUET_PATH, index=False)


def get_file_size(path):
    try:
        return os.path.getsize(path)
    except (OSError, FileNotFoundError):
        return 0


def get_frame_count_ffprobe(video_path):
    if not os.path.exists(video_path):
        return 0
    cmd = [
        "ffprobe",
        "-v", "error",
        "-select_streams", "v:0",
        "-count_packets",
        "-show_entries", "stream=nb_read_packets",
        "-of", "csv=p=0",
        video_path
    ]
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=300)
        if result.returncode == 0 and result.stdout.strip().isdigit():
            return int(result.stdout.strip())
    except Exception as e:
        print(f"⚠️ Error contando frames con ffprobe: {e}")
    return 0


def download_with_ffmpeg(rtsp_url, output_path):
    """Descarga SIN -t, solo mediante starttime/endtime en la URL"""
    cmd = [
        "ffmpeg",
        "-y",
        "-rtsp_transport", "tcp",
        "-i", rtsp_url,
        "-c", "copy",
        output_path
    ]
    try:
        print(rtsp_url)
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        print(f"⚠️ Timeout en descarga de {output_path}")
        return False
    except Exception as e:
        print(f"⚠️ Error en descarga: {e}")
        return False


def convert_to_4fps(input_path, output_path):
    cmd = [
        "ffmpeg",
        "-y",
        "-i", input_path,
        "-vf", "fps=4",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "28",
        "-pix_fmt", "yuv420p",
        output_path
    ]
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
        return result.returncode == 0
    except Exception:
        return False


# === Worker: procesa un minuto completo para un canal ===
def worker_process_minute(channel, minute_dt):
    end_dt = minute_dt + timedelta(minutes=CLIP_DURATION_MIN)
    timestamp_str = minute_dt.strftime("%Y%m%d_%H%M%S")
    tmp_raw = os.path.join(BASE_TMP, f"raw_CAM{channel}_{timestamp_str}.mp4")
    final_dir = ensure_output_dir(channel)
    final_path = os.path.join(final_dir, f"CAP_CAM{channel}_{timestamp_str}.mp4")

    print(f"📥 [Canal {channel}] Descargando: {minute_dt} → {end_dt}")

    rtsp_url = get_rtsp_url(channel, minute_dt, end_dt)

    start_time = time.time()
    success = download_with_ffmpeg(rtsp_url, tmp_raw)
    original_size = get_file_size(tmp_raw) if success else 0

    final_size = 0
    frame_count = 0
    if success:
        success = convert_to_4fps(tmp_raw, final_path)
        if success:
            final_size = get_file_size(final_path)
            frame_count = get_frame_count_ffprobe(final_path)

        # Limpiar archivo temporal
        if os.path.exists(tmp_raw):
            try:
                os.remove(tmp_raw)
            except:
                pass

    duration_total = time.time() - start_time

    append_to_parquet([{
        'timestamp': minute_dt,
        'filename': os.path.basename(final_path),
        'saved': success,
        'download_duration_sec': round(duration_total, 2),
        'original_size_bytes': original_size,
        'final_size_bytes': final_size,
        'frame_count': frame_count
    }])

    status = "✅" if success else "⚠️"
    orig_mb = original_size / (1024**2)
    final_mb = final_size / (1024**2)
    print(f"{status} [Canal {channel}] {minute_dt} | {duration_total:.1f}s | {orig_mb:.1f} → {final_mb:.1f} MB | {frame_count} frames")


# === Worker thread persistente ===
def channel_worker(channel, work_queue):
    while True:
        try:
            minute_dt = work_queue.get()
            if minute_dt is None:
                break
            try:
                worker_process_minute(channel, minute_dt)
            except Exception as e:
                print(f"❌ Error en canal {channel}, minuto {minute_dt}: {e}")
            finally:
                work_queue.task_done()
        except Exception as e:
            print(f"⚠️ Worker del canal {channel} falló: {e}")
            time.sleep(1)


def floor_to_clip_boundary(dt: datetime, clip_minutes: int) -> datetime:
    """Redondea dt hacia abajo al inicio del clip más reciente de duración clip_minutes."""
    if clip_minutes <= 0:
        raise ValueError("clip_minutes debe ser positivo")
    minutes_since_midnight = dt.hour * 60 + dt.minute
    aligned_minutes = (minutes_since_midnight // clip_minutes) * clip_minutes
    new_hour = aligned_minutes // 60
    new_minute = aligned_minutes % 60
    return dt.replace(hour=new_hour, minute=new_minute, second=0, microsecond=0)


# === Función principal ===
def main():
    now_with_tz = datetime.now(TZ)
    now_naive = now_with_tz.replace(tzinfo=None, second=0, microsecond=0)
    print(f"🕒 Hora actual del sistema (con TZ): {now_with_tz}")
    print(f"🕒 Hora usada en el script (naive, ART): {now_naive}")

    print(f"▶ Modo paralelo: {STREAMS_PER_CHANNEL} streams por canal")
    print(f"   Clip: {CLIP_DURATION_MIN} min | Delay configurado: {DELAY_MIN} min | Gap mínimo real: {MIN_GAP_MINUTES} min")

    # --- Iniciar workers persistentes ---
    queues = {}
    threads = []

    for channel in CHANNELS:
        q = queue.Queue()
        queues[channel] = q
        for _ in range(STREAMS_PER_CHANNEL):
            t = threading.Thread(target=channel_worker, args=(channel, q), daemon=True)
            t.start()
            threads.append(t)

    # --- Fase 1: Backlog histórico ---
    # ✅ Ajuste: el clip más reciente descargable debe TERMINAR ≥ MIN_GAP_MINUTES atrás
    latest_allowed_clip_end = now_naive - timedelta(minutes=MIN_GAP_MINUTES)
    latest_allowed_start = latest_allowed_clip_end - timedelta(minutes=CLIP_DURATION_MIN)
    target_time = floor_to_clip_boundary(latest_allowed_start, CLIP_DURATION_MIN)

    last_processed = get_last_timestamp_from_parquet()

    if last_processed:
        last_processed = floor_to_clip_boundary(last_processed, CLIP_DURATION_MIN)
        start_time = last_processed + timedelta(minutes=CLIP_DURATION_MIN)
        pending = []
        current = start_time
        while current <= target_time:
            pending.append(current)
            current += timedelta(minutes=CLIP_DURATION_MIN)

        if pending:
            print(f"📥 Descargando backlog: {len(pending)} clips ({pending[0]} → {pending[-1]})")
            for minute in pending:
                for channel in CHANNELS:
                    queues[channel].put(minute)
            for q in queues.values():
                q.join()
            print("✅ Backlog completado.")
            next_clip_start = pending[-1] + timedelta(minutes=CLIP_DURATION_MIN)
        else:
            next_clip_start = last_processed + timedelta(minutes=CLIP_DURATION_MIN)
    else:
        next_clip_start = target_time
        print(f"🆕 Sin historial. Comenzando desde: {next_clip_start}")

    # --- Fase 2: Modo pseudo-realtime (infinito) ---
    print("🔁 Entrando en modo pseudo-realtime con gap mínimo de 4 minutos...")
    print(f"   Próximo clip: {next_clip_start}")

    while True:
        now_with_tz = datetime.now(TZ)
        now_naive = now_with_tz.replace(tzinfo=None, second=0, microsecond=0)

        clip_end_time = next_clip_start + timedelta(minutes=CLIP_DURATION_MIN)
        min_allowed_end = now_naive - timedelta(minutes=MIN_GAP_MINUTES)  # 🔑 gap absoluto

        if clip_end_time <= min_allowed_end:
            gap_actual_min = int((now_naive - clip_end_time).total_seconds() // 60)
            print(f"⏰ Clip listo: {next_clip_start} → {clip_end_time} | gap: {gap_actual_min} min")
            for channel in CHANNELS:
                queues[channel].put(next_clip_start)
            next_clip_start += timedelta(minutes=CLIP_DURATION_MIN)
        else:
            # Esperar hasta que el clip entre en la ventana segura
            remaining_sec = (clip_end_time - min_allowed_end).total_seconds()
            sleep_time = max(1, min(5, remaining_sec))
            time.sleep(sleep_time)


# === Ejecución ===
if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n🛑 Interrumpido por el usuario.")
    except Exception as e:
        print(f"\n💥 Error crítico: {e}")
        raise