import os, shutil, re, base64, json
from fastapi import APIRouter, HTTPException, Body
from typing import Dict
from app.config import SYSTEM_STATUS, SMTP_CONFIG
from app.utils.daily_report import load_daily_report_config, save_daily_report_config, send_report, send_retro_email

router = APIRouter()

@router.get("/api/v2/system/status")
def system_status():
    night_cfg = get_night_det_config_local()
    from datetime import datetime
    
    night_status = "Deshabilitado"
    if night_cfg.get("enabled"):
        # Importamos la lógica de tiempo (copy-paste de la que usa el tracker para consistencia)
        if is_now_night(night_cfg):
            night_status = "Activo (Vigilando)"
        else:
            night_status = "Activo (En espera)"

    return {
        "status": SYSTEM_STATUS, 
        "recipients": SMTP_CONFIG['recipients'], 
        "smtp_server": SMTP_CONFIG['server'],
        "ll_fix_enabled": get_ll_config().get("enabled", False),
        "night_det_enabled": night_cfg.get("enabled", False),
        "night_det_status": night_status,
        "night_det_emails": night_cfg.get("emails", ""),
        "glm4_auditor_enabled": get_glm4_config().get("enabled", False)
    }

def is_now_night(config):
    from datetime import datetime
    now = datetime.now().time()
    try:
        start = datetime.strptime(config.get('start_time', '20:00'), "%H:%M").time()
        end = datetime.strptime(config.get('end_time', '06:00'), "%H:%M").time()
        if start < end:
            return start <= now <= end
        else:
            return now >= start or now <= end
    except: return False

def get_night_det_config_local():
    path = "/srv/dashboard/config/night_detection.json"
    if not os.path.exists(path): return {"enabled": False}
    try:
        with open(path, 'r') as f: return json.load(f)
    except: return {"enabled": False}

# === REPORTES DIARIOS & RETROACTIVOS ===

@router.get("/api/v2/config/daily-report")
def get_daily_report_settings():
    return load_daily_report_config()

@router.post("/api/v2/config/daily-report")
def set_daily_report_settings(
    pending_report: Dict = Body(..., embed=True),
    full_report: Dict = Body(..., embed=True)
):
    if pending_report.get("enabled") and not pending_report.get("email"):
        raise HTTPException(400, "Falta email en reporte pendientes")
    if full_report.get("enabled") and not full_report.get("email"):
        raise HTTPException(400, "Falta email en reporte completo")

    old = load_daily_report_config()
    
    # Lógica inteligente: Si cambiamos la hora o habilitamos, reseteamos last_run para que corra hoy
    # PENDING REPORT
    if (pending_report.get("time") != old.get("pending_report", {}).get("time")) or \
       (pending_report.get("enabled") and not old.get("pending_report", {}).get("enabled")):
        pending_report["last_run"] = "" # Reset para forzar ejecución
    else:
        pending_report["last_run"] = old.get("pending_report", {}).get("last_run", "")

    # FULL REPORT
    if (full_report.get("time") != old.get("full_report", {}).get("time")) or \
       (full_report.get("enabled") and not old.get("full_report", {}).get("enabled")):
        full_report["last_run"] = "" # Reset para forzar ejecución
    else:
        full_report["last_run"] = old.get("full_report", {}).get("last_run", "")

    save_daily_report_config({ "pending_report": pending_report, "full_report": full_report })
    return {"ok": True}

# --- NUEVO: CONFIGURACIÓN GLM-4 AUDITOR ---
GLM4_CONFIG_PATH = "/srv/dashboard/config/glm4_config.json"

def get_glm4_config():
    if not os.path.exists(GLM4_CONFIG_PATH): return {"enabled": False}
    try:
        with open(GLM4_CONFIG_PATH, 'r') as f: return json.load(f)
    except: return {"enabled": False}

@router.get("/api/v2/config/glm4-auditor-status")
def get_glm4_status():
    return get_glm4_config()

@router.post("/api/v2/config/glm4-auditor-status")
def set_glm4_status(payload: Dict = Body(...)):
    enabled = payload.get("enabled", False)
    os.makedirs(os.path.dirname(GLM4_CONFIG_PATH), exist_ok=True)
    with open(GLM4_CONFIG_PATH, 'w') as f:
        json.dump({"enabled": enabled}, f)
    return {"ok": True}

@router.post("/api/v2/tools/test-daily-report")
def test_daily_report(type: str = Body(..., embed=True)):
    ok, msg = send_report(type)
    if ok: return {"ok": True, "msg": msg}
    return {"ok": False, "error": msg}

@router.post("/api/v2/tools/run-retro-report")
def run_retro_report(date: str = Body(..., embed=True), email: str = Body(..., embed=True)):
    if not date or not email: raise HTTPException(400, "Faltan datos")
    ok, msg = send_retro_email(date, email)
    if ok: return {"ok": True, "msg": msg}
    return {"ok": False, "error": msg}

# --- NUEVO: CONFIGURACIÓN LL000LL ---
LL_CONFIG_PATH = "/srv/dashboard/config/ll_fix_config.json"

def get_ll_config():
    if not os.path.exists(LL_CONFIG_PATH): return {"enabled": False}
    try:
        with open(LL_CONFIG_PATH, 'r') as f: return json.load(f)
    except: return {"enabled": False}

@router.get("/api/v2/config/ll000ll-status")
def get_ll_status():
    return get_ll_config()

@router.post("/api/v2/config/ll000ll-status")
def set_ll_status(payload: Dict = Body(...)):
    enabled = payload.get("enabled", False)
    os.makedirs(os.path.dirname(LL_CONFIG_PATH), exist_ok=True)
    with open(LL_CONFIG_PATH, 'w') as f:
        json.dump({"enabled": enabled}, f)
    return {"ok": True}