
import os
import subprocess
import sys
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

# Auto-flush stdout
sys.stdout.reconfigure(line_buffering=True)

NVR_USER = os.getenv("NVR_USER", "")
NVR_PASS = os.getenv("NVR_PASS", "")
NVR_IP = os.getenv("NVR_IP", "")
NVR_PORT = os.getenv("NVR_PORT", "554")
CHANNEL = 16
OUTPUT_DIR = "/srv/capture/data/CAM16"
TMP_DIR = "/srv/capture/tmp"

os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(TMP_DIR, exist_ok=True)

def download_and_convert(dt):
    start_str = dt.strftime("%Y_%m_%d_%H_%M_%S")
    end_dt = dt + timedelta(minutes=1)
    end_str = end_dt.strftime("%Y_%m_%d_%H_%M_%S")
    
    timestamp_str = dt.strftime("%Y%m%d_%H%M%S")
    raw_path = os.path.join(TMP_DIR, f"repair_raw_{timestamp_str}.mp4")
    final_path = os.path.join(OUTPUT_DIR, f"CAP_CAM16_{timestamp_str}.mp4")
    
    if os.path.exists(final_path) and os.path.getsize(final_path) > 1000000:
        print(f"Skipping {final_path} (exists)")
        return
    
    url = f"rtsp://{NVR_USER}:{NVR_PASS}@{NVR_IP}:{NVR_PORT}/cam/playback?channel={CHANNEL}&starttime={start_str}&endtime={end_str}"
    
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Downloading {timestamp_str}...")
    cmd_dl = [
        "ffmpeg", "-y", "-rtsp_transport", "tcp",
        "-i", url, "-t", "60", "-c", "copy", raw_path
    ]
    res_dl = subprocess.run(cmd_dl, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    
    if res_dl.returncode == 0 and os.path.exists(raw_path) and os.path.getsize(raw_path) > 0:
        print(f"   Converting {timestamp_str} to 4fps...")
        cmd_cv = [
            "ffmpeg", "-y", "-i", raw_path, "-vf", "fps=4",
            "-c:v", "libx264", "-preset", "fast", "-crf", "28",
            "-pix_fmt", "yuv420p", final_path
        ]
        res_cv = subprocess.run(cmd_cv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if res_cv.returncode == 0:
            print(f"   ✅ Done: {timestamp_str}")
        else:
            print(f"   ❌ Conversion failed: {timestamp_str}")
        
        if os.path.exists(raw_path):
            os.remove(raw_path)
    else:
        print(f"   ❌ Download failed: {timestamp_str}")

def main():
    start_time = datetime.now().replace(hour=5, minute=0, second=0, microsecond=0)
    end_time = datetime.now().replace(hour=9, minute=50, second=0, microsecond=0)
    
    print(f"Starting repair gap from {start_time} to {end_time}")
    curr = start_time
    while curr < end_time:
        download_and_convert(curr)
        curr += timedelta(minutes=1)

if __name__ == "__main__":
    main()
