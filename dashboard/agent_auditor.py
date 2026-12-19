# /srv/dashboard/agent_auditor.py
import os
import time
import sys
import logging
import base64

# Aseguramos que el agente pueda ver los módulos de tu app
sys.path.append("/srv/dashboard")

from app.database import get_db_connection
from app.utils.ai import audit_image_analysis
from app.utils.email_sender import send_email_via_smtp
from psycopg2.extras import RealDictCursor

# --- CONFIGURACIÓN DEL AGENTE ---
TARGET_EMAIL = os.getenv("ADMIN_EMAIL", "destinatario@example.com")
CHECK_INTERVAL = 60  # Revisar cada 60 segundos (ajustable)
CONFIDENCE_THRESHOLD = 0.8 # Solo corregir si la IA está muy segura

# Configuración de logs para que el Agente te hable en el chat
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')

def run_audit_cycle():
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            # 1. Buscar candidatos: Eventos recientes marcados como SIN escalera
            # que NO hayan sido auditados previamente (tabla ai_deep_clean_log)
            cur.execute("""
                SELECT e.event_id, e.event_timestamp, e.patente_norm, 
                       COALESCE(e.img_auto, e.img_auto_thumb) as img_blob
                FROM events e
                LEFT JOIN events_user_override o ON e.event_id = o.event_id
                WHERE 
                    e.event_timestamp >= (NOW() - INTERVAL '1 hour')
                    AND COALESCE(o.user_has_escalera, e.has_escalera) = FALSE
                    AND e.event_id NOT IN (SELECT event_id FROM ai_deep_clean_log)
                ORDER BY e.event_timestamp DESC
                LIMIT 10
            """)
            
            candidates = cur.fetchall()
            
            if not candidates:
                print("💤 Sin nuevos eventos sospechosos...")
                return

            print(f"🕵️  Analizando {len(candidates)} vehículos marcados 'SIN'...")

            for item in candidates:
                eid = item['event_id']
                pat = item['patente_norm'] or "Desconocido"
                img = bytes(item['img_blob']) if item['img_blob'] else None

                if not img: continue

                # 2. Registrar auditoría para no repetir
                cur.execute("INSERT INTO ai_deep_clean_log (event_id) VALUES (%s) ON CONFLICT DO NOTHING", (eid,))
                conn.commit()

                # 3. CONSULTAR AL JUEZ IA (Vision)
                # Usamos tu función existente que ya conecta con OpenRouter/Qwen
                verdict = audit_image_analysis(img)
                
                # 4. DECISIÓN
                if verdict.get('has_ladder'):
                    reason = verdict.get('reason', 'Detectado por Agente Auditor')
                    print(f"🚨 ¡ERROR ENCONTRADO! {pat} TIENE ESCALERA. Corrigiendo...")

                    # A. Corregir DB
                    cur.execute("""
                        INSERT INTO events_user_override (event_id, user_has_escalera) 
                        VALUES (%s, TRUE) 
                        ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = TRUE
                    """, (eid,))
                    
                    # Actualizar tabla principal para reflejo inmediato
                    cur.execute("UPDATE events SET has_escalera = TRUE WHERE event_id = %s", (eid,))
                    conn.commit()

                    # B. Notificar por Email
                    enviar_notificacion(pat, item['event_timestamp'], img, reason)
                else:
                    print(f"✅ {pat}: Confirmado SIN escalera.")

    except Exception as e:
        print(f"❌ Error en ciclo del agente: {e}")
    finally:
        conn.close()

def enviar_notificacion(patente, fecha, img_bytes, razon):
    subject = f"👮 Agente Auditor: Corrección en {patente}"
    img_b64 = base64.b64encode(img_bytes).decode('utf-8')
    
    html = f"""
    <div style="font-family:sans-serif; padding:20px; border:1px solid #ccc;">
        <h2 style="color:#d97706;">👮 Reporte de Agente Auditor</h2>
        <p>He detectado un <strong>Falso Negativo</strong> que el sistema principal omitió.</p>
        <ul>
            <li><strong>Vehículo:</strong> {patente}</li>
            <li><strong>Hora:</strong> {fecha.strftime('%H:%M')}</li>
            <li><strong>Corrección:</strong> Cambiado de SIN a <strong>CON ESCALERA</strong>.</li>
            <li><strong>Motivo IA:</strong> {razon}</li>
        </ul>
        <img src="cid:evidence" style="max-width:100%; border:2px solid #d97706;">
    </div>
    """
    send_email_via_smtp([TARGET_EMAIL], subject, html, [('evidence', img_b64)])
    print(f"📧 Email enviado a {TARGET_EMAIL}")

if __name__ == "__main__":
    print("👮 AGENTE AUDITOR INICIADO")
    print(f"   Vigilando falsos negativos para: {TARGET_EMAIL}")
    
    while True:
        run_audit_cycle()
        time.sleep(CHECK_INTERVAL)