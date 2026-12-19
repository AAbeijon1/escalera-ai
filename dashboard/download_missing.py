
import os
import subprocess
import time
from dotenv import load_dotenv

load_dotenv()

NVR_USER = os.getenv("NVR_USER", "")
NVR_PASS = os.getenv("NVR_PASS", "")
NVR_IP = os.getenv("NVR_IP", "")
NVR_PORT = os.getenv("NVR_PORT", "554")
CHANNEL = 16

# 2025-12-27 21:46:57 is the target.
# Download 21:45:00 to 21:50:00
START_STR = "2025_12_27_21_45_00"
END_STR   = "2025_12_27_21_50_00"
FILENAME  = "CAP_CAM16_20251227_214500.mp4"
OUTPUT_DIR = "/srv/capture/data/CAM16"
OUTPUT_PATH = os.path.join(OUTPUT_DIR, FILENAME)

RTSP_URL = f"rtsp://{NVR_USER}:{NVR_PASS}@{NVR_IP}:{NVR_PORT}/cam/playback?channel={CHANNEL}&starttime={START_STR}&endtime={END_STR}"

def main():
    if not os.path.exists(OUTPUT_DIR):
        print(f"Creating dir: {OUTPUT_DIR}")
        os.makedirs(OUTPUT_DIR, exist_ok=True)

    print(f"Downloading to {OUTPUT_PATH}...")
    print(f"URL: {RTSP_URL}")

    cmd = [
        "ffmpeg", "-y",
        "-rtsp_transport", "tcp",
        "-i", RTSP_URL,
        "-c", "copy",
        OUTPUT_PATH
    ]

    try:
        start_t = time.time()
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        dur = time.time() - start_t
        
        if res.returncode == 0 and os.path.exists(OUTPUT_PATH) and os.path.getsize(OUTPUT_PATH) > 0:
            size_mb = os.path.getsize(OUTPUT_PATH) / (1024*1024)
            print(f"✅ Success! Size: {size_mb:.2f} MB. Duration: {dur:.1f}s")
        else:
            print("❌ Failed.")
            print("Stderr:", res.stderr.decode('utf-8')[-500:])
    except Exception as e:
        print(f"❌ Exception: {e}")

if __name__ == "__main__":
    main()
