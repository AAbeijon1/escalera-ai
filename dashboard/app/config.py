import os
import logging
import threading
import psycopg2
from dotenv import load_dotenv
from fastapi.templating import Jinja2Templates

load_dotenv()

# --- DB CONFIG (Defined later or use duplicating env vars here for early access if needed, but better to dedup) ---
# Actually, since DB_CONFIG is already defined later in the file (lines 45-51), we should just use that or move it up.
# Let's move everything up to be clean.

# --- DB CONFIG ---
DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'database': os.getenv('DB_NAME', 'escalera'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', ''),
}

def get_db_connection():
    return psycopg2.connect(**DB_CONFIG)

# --- LOGGING ---
logging.basicConfig(
    filename='/srv/dashboard/vigilancia.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("Dashboard")
console = logging.StreamHandler()
console.setLevel(logging.INFO)
logging.getLogger('').addHandler(console)

# --- RUTAS ---
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")
EVIDENCE_DIR = os.path.join(STATIC_DIR, "evidence")
WHITELIST_PATH = "/srv/ocr/config/whitelist.txt"
# NUEVO: Ruta para guardar la config del reporte diario
DAILY_REPORT_CONFIG_PATH = "/srv/dashboard/config/daily_report.json" 
NIGHT_DETECTION_CONFIG_PATH = "/srv/dashboard/config/night_detection.json"

os.makedirs(EVIDENCE_DIR, exist_ok=True)
# Asegurar que existe directorio de config
os.makedirs(os.path.dirname(DAILY_REPORT_CONFIG_PATH), exist_ok=True)

templates = Jinja2Templates(directory=TEMPLATES_DIR)

# --- DB CONFIG ---


# --- NVR & EMAIL ---
NVR_USER = os.getenv("NVR_USER", "")
NVR_PASS = os.getenv("NVR_PASS", "")
NVR_IP   = os.getenv("NVR_IP", "") 
NVR_PORT = os.getenv("NVR_PORT", "554")
DASHBOARD_BASE_URL = os.getenv("DASHBOARD_BASE_URL", "http://localhost:8051").rstrip("/")

raw_recipients = os.getenv('ALERT_RECIPIENTS', '')
recipients_list = [e.strip() for e in raw_recipients.split(',') if e.strip()]

SMTP_CONFIG = {
    'server': os.getenv('SMTP_SERVER', 'smtp.gmail.com'),
    'port': int(os.getenv('SMTP_PORT', '587')),
    'user': os.getenv('SMTP_USER', ''),
    'password': os.getenv('SMTP_PASSWORD', ''),
    'recipients': recipients_list,
    'admin_email': os.getenv('ADMIN_EMAIL', 'destinatario@example.com') 
}

# --- LLM CONFIG (JUEZ) ---
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
LLM_MODEL = "qwen/qwen3-vl-30b-a3b-instruct" 

# --- ESTADO SISTEMA ---
SYSTEM_STATUS = {
    'vigilance_active': False,
    'last_check': None,
    'last_error': None
}

download_semaphore = threading.BoundedSemaphore(value=2)