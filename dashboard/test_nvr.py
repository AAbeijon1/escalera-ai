import os
import subprocess
import socket
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv()

# --- CONFIGURACIÓN A PROBAR ---
NVR_IP = os.getenv("NVR_IP", "")  # IP del NVR (configurar en .env)
NVR_PORT = int(os.getenv("NVR_PORT", "554"))
NVR_USER = os.getenv("NVR_USER", "")
NVR_PASS = os.getenv("NVR_PASS", "")
CHANNEL = 16

def check_port(ip, port):
    print(f"\n1️⃣  PROBANDO CONEXIÓN A {ip}:{port}...")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(3)
    result = sock.connect_ex((ip, port))
    sock.close()
    if result == 0:
        print("   ✅ Puerto abierto y accesible.")
        return True
    else:
        print("   ❌ PUERTO CERRADO o INACCESIBLE. Revisa firewall/red.")
        return False

def run_ffmpeg_test(desc, url, output_file):
    print(f"\n{desc}...")
    print(f"   URL: {url}")
    
    # Comando simple sin re-encodeo para probar conexión
    cmd = [
        "ffmpeg", "-y", 
        "-rtsp_transport", "tcp", 
        "-i", url,
        "-t", "5",  # Solo 5 segundos
        "-c", "copy",
        output_file
    ]
    
    try:
        # Ejecutamos y capturamos salida para ver el error real
        process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        
        if process.returncode == 0 and os.path.exists(output_file) and os.path.getsize(output_file) > 0:
            print(f"   ✅ ÉXITO. Video generado: {output_file} ({os.path.getsize(output_file)} bytes)")
            return True
        else:
            print("   ❌ FALLÓ FFMPEG.")
            print(f"   STDERR (Últimas lineas):")
            print(process.stderr.decode('utf-8')[-500:]) # Imprimir los últimos 500 caracteres del error
            return False
    except subprocess.TimeoutExpired:
        print("   ❌ TIMEOUT (El NVR no respondió en 20 segundos).")
        return False
    except Exception as e:
        print(f"   ❌ EXCEPCIÓN: {e}")
        return False

# --- EJECUCIÓN ---

if check_port(NVR_IP, NVR_PORT):
    
    # 2️⃣ PRUEBA DE STREAM EN VIVO (Live)
    # URL Genérica Dahua/Hikvision para live
    live_url = f"rtsp://{NVR_USER}:{NVR_PASS}@{NVR_IP}:{NVR_PORT}/cam/realmonitor?channel={CHANNEL}&subtype=1"
    # Si tu NVR es Hikvision, a veces es: /Streaming/Channels/1601
    
    run_ffmpeg_test("2️⃣  PRUEBA LIVE (Tiempo Real)", live_url, "/tmp/test_live.mp4")

    # 3️⃣ PRUEBA DE PLAYBACK (Grabación de hace 10 minutos)
    now = datetime.now()
    start_dt = now - timedelta(minutes=10)
    end_dt = start_dt + timedelta(seconds=10)
    
    start_str = start_dt.strftime("%Y_%m_%d_%H_%M_%S")
    end_str = end_dt.strftime("%Y_%m_%d_%H_%M_%S")
    
    playback_url = f"rtsp://{NVR_USER}:{NVR_PASS}@{NVR_IP}:{NVR_PORT}/cam/playback?channel={CHANNEL}&starttime={start_str}&endtime={end_str}"
    
    run_ffmpeg_test("3️⃣  PRUEBA PLAYBACK (Grabación)", playback_url, "/tmp/test_playback.mp4")