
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

START_STR = "2026_01_26_05_00_00"
END_STR   = "2026_01_26_05_01_00"
FILENAME  = "CAP_CAM16_20260126_050000.mp4"
OUTPUT_DIR = "/srv/capture/data/CAM16"
OUTPUT_PATH = os.path.join(OUTPUT_DIR, FILENAME)

RTSP_URL = f"rtsp://{NVR_USER}:{NVR_PASS}@{NVR_IP}:{NVR_PORT}/cam/playback?channel={CHANNEL}&starttime={START_STR}&endtime={END_STR}"

def main():
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR, exist_ok=True)

    print(f"Testing download: {RTSP_URL}")
    cmd = [
        "ffmpeg", "-y",
        "-rtsp_transport", "tcp",
        "-i", RTSP_URL,
        "-t", "60",
        "-c", "copy",
        OUTPUT_PATH
    ]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode == 0 and os.path.exists(OUTPUT_PATH) and os.path.getsize(OUTPUT_PATH) > 0:
        print(f"✅ Success! Size: {os.path.getsize(OUTPUT_PATH)/1024/1024:.2f} MB")
    else:
        print(f"❌ Failed. Return code: {res.returncode}")
        print(res.stderr.decode()[-200:])

if __name__ == "__main__":
    main()
