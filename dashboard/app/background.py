import asyncio, logging, base64, threading, json
from datetime import datetime
from zoneinfo import ZoneInfo
from psycopg2.extras import RealDictCursor
from app.config import SYSTEM_STATUS, SMTP_CONFIG
from app.database import get_db_connection
from app.utils import (
    download_forensic_clip, process_image_for_display, generate_history_pdf,
    send_rich_alert_email, consult_llm_judge, send_judge_correction_email, combine_images_side_by_side,
    audit_glm4_analysis, save_for_retraining
)
from app.utils.daily_report import load_daily_report_config, save_daily_report_config, send_report
from app.routes_config import get_ll_config, get_glm4_config
import re
from app.utils.email_sender import send_email_via_smtp

# ZONA HORARIA FIJA: ARGENTINA
TZ_ARG = ZoneInfo("America/Argentina/Buenos_Aires")

async def vigilance_loop():
    logging.info("👀 Servicio de Vigilancia Automática: INICIADO")
    SYSTEM_STATUS["vigilance_active"] = True
    
    # Espera inicial
    await asyncio.sleep(5)

    while True:
        try:
            # 1. Obtener hora actual en Argentina
            now = datetime.now(TZ_ARG)
            SYSTEM_STATUS["last_check"] = now.isoformat()
            today_str = now.strftime("%Y-%m-%d")
            
            # --- 1. SCHEDULER DE REPORTES DIARIOS ---
            try:
                config = load_daily_report_config()
                
                for r_type in ["pending_report", "full_report"]:
                    cfg = config.get(r_type, {})
                    
                    if cfg.get("enabled") and cfg.get("time") and cfg.get("email"):
                        t_str = cfg["time"]
                        if len(t_str) == 5: t_str += ":00"
                        
                        try:
                            target_time = datetime.strptime(t_str, "%H:%M:%S").time()
                            target_dt = datetime.combine(now.date(), target_time).replace(tzinfo=TZ_ARG)
                        except ValueError:
                            continue 

                        last_run = cfg.get("last_run", "")

                        # Lógica de disparo
                        if now >= target_dt and last_run != today_str:
                            logging.info(f"📧 ¡HORA DEL REPORTE! Ejecutando {r_type}...")
                            
                            ok, msg = send_report(r_type)
                            
                            if ok:
                                logging.info(f"✅ {r_type} ENVIADO a {cfg.get('email')}")
                                config[r_type]["last_run"] = today_str
                                save_daily_report_config(config)
                            else:
                                logging.error(f"❌ Error al enviar {r_type}: {msg}")

            except Exception as e_rep:
                logging.error(f"Error en scheduler: {e_rep}")

            # --- 2. VIGILANCIA DE ALERTAS (JUEZ IA) ---
            conn = get_db_connection()
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                sql = """
                SELECT e_in.event_id as event_id_in, e_in.event_timestamp as fecha_in, COALESCE(o_in.user_plate, e_in.patente_norm) as patente,
                    e_in.img_patente_thumb as in_pat_thumb, e_in.img_auto_thumb as in_auto_thumb, e_in.img_patente as in_pat_full, e_in.img_auto as in_auto_full,
                    prev.event_timestamp as fecha_out, prev.img_patente_thumb as out_pat_thumb, prev.img_auto_thumb as out_auto_thumb, prev.img_patente as out_pat_full, prev.img_auto as out_auto_full
                FROM events e_in
                LEFT JOIN events_user_override o_in ON e_in.event_id = o_in.event_id
                LEFT JOIN sent_alerts sa ON e_in.event_id = sa.event_id_in
                JOIN LATERAL (
                    SELECT e2.event_timestamp, COALESCE(o2.user_direction, e2.direccion) as direction, COALESCE(o2.user_has_escalera, e2.has_escalera) as has_escalera,
                        e2.img_patente_thumb, e2.img_auto_thumb, e2.img_patente, e2.img_auto
                    FROM events e2 LEFT JOIN events_user_override o2 ON e2.event_id = o2.event_id
                    WHERE COALESCE(o2.user_plate, e2.patente_norm) = COALESCE(o_in.user_plate, e_in.patente_norm)
                      AND e2.event_timestamp < e_in.event_timestamp
                    ORDER BY e2.event_timestamp DESC LIMIT 1
                ) prev ON TRUE
                WHERE e_in.event_timestamp >= (NOW() - INTERVAL '24 HOURS')
                  AND COALESCE(o_in.user_direction, e_in.direccion) = 'IN'
                  AND COALESCE(o_in.user_has_escalera, e_in.has_escalera) = FALSE
                  AND prev.direction = 'OUT' AND prev.has_escalera = TRUE
                  AND sa.event_id_in IS NULL
                """
                cur.execute(sql)
                alerts = cur.fetchall()

                # --- NUEVA LÓGICA: INTERCEPTOR LL000LL ---
                ll_config = get_ll_config()
                is_fix_enabled = ll_config.get("enabled", False)
                
                for alert in alerts:
                    p, eid = alert['patente'], alert['event_id_in']
                    
                    # 1. CHEQUEO DE FORMATO LL000LL (Solo si habilitado)
                    if is_fix_enabled and re.match(r"^LL\d{3}LL$", p):
                        logging.info(f"🔧 DETECTADO LL000LL ({p}). Corrigiendo y cancelando alerta.")
                        
                        # A. Calcular nueva patente
                        new_plate = p[:-1] + "?" # AB123CD -> AB123C?
                        
                        # B. Corregir en Base de Datos (Override)
                        cur.execute("""
                            INSERT INTO events_user_override (event_id, user_plate) 
                            VALUES (%s, %s) 
                            ON CONFLICT (event_id) DO UPDATE SET user_plate = EXCLUDED.user_plate
                        """, (eid, new_plate))
                        
                        # C. Enviar Email Informativo (NO DE ALERTA)
                        # Usamos las imágenes que ya trajo la query
                        img_in_b64 = base64.b64encode(alert['in_auto_thumb'] or b'').decode('utf-8')
                        
                        html_body = f"""
                        <html><body style="font-family:Arial; padding:20px;">
                            <div style="background:#eab308; color:white; padding:15px; border-radius:6px;">
                                <h3>🔧 Corrección Automática de Formato</h3>
                            </div>
                            <p>El sistema detectó una patente con formato antiguo ambiguo (LL000LL) durante una alerta.</p>
                            <ul>
                                <li><b>Original:</b> {p}</li>
                                <li><b>Corregida:</b> {new_plate}</li>
                                <li><b>Acción:</b> Alerta de seguridad cancelada. Registro actualizado.</li>
                                <li><b>Hora:</b> {alert['fecha_in'].strftime("%d/%m %H:%M")}</li>
                            </ul>
                            <p><i>Nota: Se ha agregado un signo de pregunta al final para diferenciarla.</i></p>
                            <img src="cid:evidence_img" style="width:100%; max-width:400px; border:1px solid #ccc;">
                        </body></html>
                        """
                        
                        images = []
                        if img_in_b64: images.append(('evidence_img', img_in_b64))
                        
                        send_email_via_smtp(SMTP_CONFIG['recipients'], f"🔧 Auto-Corrección: {p} -> {new_plate}", html_body, images)
                        
                        # D. Marcar como procesada para que no vuelva a salir en el loop
                        # Insertamos en sent_alerts para "silenciarla" del loop principal
                        cur.execute("INSERT INTO sent_alerts (event_id_in, patente) VALUES (%s, %s)", (eid, new_plate))
                        conn.commit()
                        
                        # E. SALTAR el resto del bucle (Juez IA y Alerta Roja)
                        continue 
                    
                    # --- FIN INTERCEPTOR ---

                    logging.info(f"⚡ Alerta: {p}. Consultando Juez IA...")
                    
                    img_out = bytes(alert['out_auto_full']) if alert['out_auto_full'] else None
                    img_in  = bytes(alert['in_auto_full']) if alert['in_auto_full'] else None
                    
                    verdict = consult_llm_judge(img_out, img_in)
                    
                    if verdict.get('is_false_positive'):
                        logging.info(f"⚖️ Juez 1: Falso Positivo ({p}). Corrigiendo.")
                        cur.execute("INSERT INTO events_user_override (event_id, user_has_escalera) VALUES (%s, TRUE) ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = TRUE", (eid,))
                        cur.execute("UPDATE events SET has_escalera = TRUE WHERE event_id = %s", (eid,))
                        # Guardar imagen para reentrenamiento (Corregido a CON ESCALERA)
                        save_for_retraining(img_in, True, p)
                        combined_b64 = combine_images_side_by_side(img_out, img_in)
                        send_judge_correction_email(p, alert['fecha_in'].strftime("%d/%m %H:%M"), combined_b64, verdict.get('reason', 'IA'))
                        cur.execute("INSERT INTO sent_alerts (event_id_in, patente) VALUES (%s, %s)", (eid, p))
                        conn.commit()
                    else:
                        # --- JUEZ 2: GLM-4 INTERCEPTOR ---
                        glm4_cfg = get_glm4_config()
                        is_glm4_enabled = glm4_cfg.get("enabled", False)

                        if is_glm4_enabled:
                            logging.info(f"⚖️ Juez 1 valida Alerta ({p}). Consultando Juez 2 (GLM-4)...")
                            verdict_glm4 = audit_glm4_analysis(img_in)
                            
                            if verdict_glm4.get('has_ladder'):
                                logging.info(f"⚖️ Juez 2 (GLM-4): Detuvo la Alerta. Falso Positivo ({p}). Corrigiendo.")
                                
                                # 1. Corregir Base de Datos (Igual que Juez 1)
                                cur.execute("INSERT INTO events_user_override (event_id, user_has_escalera) VALUES (%s, TRUE) ON CONFLICT (event_id) DO UPDATE SET user_has_escalera = TRUE", (eid,))
                                cur.execute("UPDATE events SET has_escalera = TRUE WHERE event_id = %s", (eid,))
                                # Guardar imagen para reentrenamiento (Corregido a CON ESCALERA por GLM-4)
                                save_for_retraining(img_in, True, p)
                                
                                # 2. Notificar Corrección
                                combined_b64 = combine_images_side_by_side(img_out, img_in)
                                reason_glm4 = f"[GLM-4] {verdict_glm4.get('reason', 'Detectado por Juez 2')}"
                                send_judge_correction_email(p, alert['fecha_in'].strftime("%d/%m %H:%M"), combined_b64, reason_glm4)
                                
                                # 3. Marcar como procesada
                                cur.execute("INSERT INTO sent_alerts (event_id_in, patente) VALUES (%s, %s)", (eid, p))
                                conn.commit()
                                continue # Saltar alerta roja
                            else:
                                logging.info(f"🚨 CONFIRMADO por Juez 2 ({p}). Enviando Alerta.")
                        else:
                            logging.info(f"🚨 Alerta Real ({p}). Notificando (Juez 2 OFF).")

                        # AMBOS JUECES CONFIRMAN ALERTA (O JUEZ 2 ESTÁ APAGADO)
                        threading.Thread(target=lambda: (download_forensic_clip(16, alert['fecha_out'], eid, "OUT"), download_forensic_clip(16, alert['fecha_in'], eid, "IN"))).start()
                            
                        ip = base64.b64encode(alert['in_pat_thumb'] or b'').decode('utf-8') if alert['in_pat_thumb'] else process_image_for_display(alert['in_pat_full'])
                        ia = base64.b64encode(alert['in_auto_thumb'] or b'').decode('utf-8') if alert['in_auto_thumb'] else process_image_for_display(alert['in_auto_full'])
                        op = base64.b64encode(alert['out_pat_thumb'] or b'').decode('utf-8') if alert['out_pat_thumb'] else process_image_for_display(alert['out_pat_full'])
                        oa = base64.b64encode(alert['out_auto_thumb'] or b'').decode('utf-8') if alert['out_auto_thumb'] else process_image_for_display(alert['out_auto_full'])

                        trip = [{"estado": "PERDIÓ ESCALERA", "salida": {"hora": alert['fecha_out'].strftime("%d/%m %H:%M"), "escalera": "CON", "patente": op, "auto": oa}, "entrada": {"hora": alert['fecha_in'].strftime("%d/%m %H:%M"), "escalera": "SIN", "patente": ip, "auto": ia}}]
                        
                        ok, msg = send_rich_alert_email(SMTP_CONFIG['recipients'], p, generate_history_pdf(p, trip), alert['fecha_in'].strftime("%d/%m %H:%M"), oa, ia, eid)
                        if ok:
                            cur.execute("INSERT INTO sent_alerts (event_id_in, patente) VALUES (%s, %s)", (eid, p))
                            conn.commit()
            conn.close()

        except Exception as e:
            SYSTEM_STATUS["last_error"] = str(e)
            logging.error(f"⚠️ Error loop: {e}")
        
        await asyncio.sleep(10)