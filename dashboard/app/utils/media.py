import os, base64, cv2, subprocess, logging
import numpy as np
from datetime import timedelta
from app.config import NVR_USER, NVR_PASS, NVR_IP, NVR_PORT, EVIDENCE_DIR, download_semaphore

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

def combine_images_side_by_side(img_bytes_left, img_bytes_right):
    """Une dos imágenes horizontalmente"""
    try:
        if not img_bytes_left or not img_bytes_right: return None
        nparr1 = np.frombuffer(img_bytes_left, np.uint8)
        img1 = cv2.imdecode(nparr1, cv2.IMREAD_COLOR)
        nparr2 = np.frombuffer(img_bytes_right, np.uint8)
        img2 = cv2.imdecode(nparr2, cv2.IMREAD_COLOR)
        
        if img1 is None or img2 is None: return None

        h1, w1 = img1.shape[:2]
        h2, w2 = img2.shape[:2]
        target_h = max(h1, h2)
        
        if h1 != target_h:
            scale = target_h / h1
            img1 = cv2.resize(img1, (int(w1 * scale), target_h))
        if h2 != target_h:
            scale = target_h / h2
            img2 = cv2.resize(img2, (int(w2 * scale), target_h))

        separator = np.zeros((target_h, 10, 3), dtype=np.uint8)
        combined = np.hstack((img1, separator, img2))
        
        success, buffer = cv2.imencode('.jpg', combined, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not success: return None
        return base64.b64encode(buffer).decode('utf-8')
    except Exception as e:
        logging.error(f"Error combinando imágenes: {e}")
        return None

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