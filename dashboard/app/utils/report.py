import io
import base64
from datetime import datetime
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from app.config import SMTP_CONFIG, DASHBOARD_BASE_URL
# Importamos el sender centralizado (el que ya arreglamos)
from app.utils.email_sender import send_email_via_smtp

def draw_b64_image(c, b64_str, x, y, max_w, max_h):
    if not b64_str: return
    try:
        c.drawImage(ImageReader(io.BytesIO(base64.b64decode(b64_str))), x, y, width=max_w, height=max_h, mask='auto', preserveAspectRatio=True, anchor='c')
    except: pass

def generate_history_pdf(patente, trips):
    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=A4)
    w, h = A4
    p.setFont("Helvetica-Bold", 18)
    p.drawString(2 * cm, h - 2 * cm, f"Incidente Vehículo: {patente}")
    p.setFont("Helvetica", 10)
    p.drawString(2 * cm, h - 2.8 * cm, f"Generado: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    y = h - 4 * cm
    
    for trip in trips:
        # Verificar si hay espacio en la página
        if y < 4 * cm:
            p.showPage()
            y = h - 2 * cm
            p.setFont("Helvetica", 10)

        p.setStrokeColor(colors.red)
        p.setLineWidth(2)
        p.rect(1.5*cm, y-3.5*cm, 18*cm, 4*cm, fill=0)
        p.setFont("Helvetica-Bold", 12)
        p.setFillColor(colors.red)
        p.drawString(2*cm, y, f"ALERTA: {trip['estado']}")
        p.setFillColor(colors.black)
        p.setFont("Helvetica", 10)
        
        # --- SALIDA ---
        if trip['salida']:
            p.drawString(2*cm, y-1*cm, "SALIDA → (Evidencia):")
            
            hora_sal = trip['salida'].get('hora', '--')
            esc_sal = trip['salida'].get('escalera', '?')
            p.drawString(6*cm, y-1*cm, f"{hora_sal} - {esc_sal} escalera")
            
            if 'patente' in trip['salida']: draw_b64_image(p, trip['salida']['patente'], 13*cm, y-2.2*cm, 3*cm, 1.5*cm)
            if 'auto' in trip['salida']: draw_b64_image(p, trip['salida']['auto'], 16.5*cm, y-2.2*cm, 3*cm, 1.5*cm)
        
        # --- ENTRADA ---
        if trip['entrada']:
            p.drawString(2*cm, y-2.5*cm, "← ENTRADA (Incidente):")
            
            hora_ent = trip['entrada'].get('hora', '--')
            esc_ent = trip['entrada'].get('escalera', '?')
            p.drawString(6*cm, y-2.5*cm, f"{hora_ent} - {esc_ent} escalera")
            
            if 'patente' in trip['entrada']: draw_b64_image(p, trip['entrada']['patente'], 13*cm, y-3.7*cm, 3*cm, 1.5*cm)
            if 'auto' in trip['entrada']: draw_b64_image(p, trip['entrada']['auto'], 16.5*cm, y-3.7*cm, 3*cm, 1.5*cm)
        
        y -= 5 * cm
        
    p.save()
    buffer.seek(0)
    return buffer

def generate_feed_pdf(events_data, filter_desc):
    """Genera un PDF con el listado de eventos actual"""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    w, h = A4
    
    # Encabezado
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(2*cm, h - 2*cm, "Reporte de Vigilancia - Escalera AI")
    
    c.setFont("Helvetica", 10)
    c.setFillColor(colors.gray)
    c.drawString(2*cm, h - 2.6*cm, f"Generado: {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    c.drawString(2*cm, h - 3.1*cm, f"Filtros: {filter_desc}")
    
    # Cabecera de Tabla
    y = h - 4.5*cm
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(2*cm, y, "FECHA/HORA")
    c.drawString(6*cm, y, "PATENTE")
    c.drawString(9*cm, y, "CAMARA")
    c.drawString(11.5*cm, y, "DIR")
    c.drawString(14*cm, y, "ESTADO")
    c.line(1.5*cm, y-0.2*cm, 19.5*cm, y-0.2*cm)
    
    y -= 0.8*cm
    c.setFont("Helvetica", 9)
    
    for ev in events_data:
        if y < 2*cm: # Nueva página
            c.showPage()
            y = h - 2*cm
            c.setFont("Helvetica", 9)
            
        c.drawString(2*cm, y, str(ev.get('fecha_hora', '--')))
        c.drawString(6*cm, y, str(ev.get('patente', '--')))
        c.drawString(9*cm, y, str(ev.get('camara_id', '--')))
        
        # Dirección
        d = ev.get('direccion', '')
        if d == 'Entra': c.setFillColor(colors.darkgreen)
        elif d == 'Sale': c.setFillColor(colors.orange)
        else: c.setFillColor(colors.black)
        c.drawString(11.5*cm, y, d)
        
        # Estado
        st = ev.get('escalera', '')
        if st == 'CON': c.setFillColor(colors.blue)
        elif st == 'SIN': c.setFillColor(colors.red)
        else: c.setFillColor(colors.black)
        c.drawString(14*cm, y, st)
        
        c.setFillColor(colors.black)
        c.setStrokeColor(colors.lightgrey)
        c.line(1.5*cm, y-0.2*cm, 19.5*cm, y-0.2*cm)
        y -= 0.6*cm

    c.save()
    buffer.seek(0)
    return buffer

def send_rich_alert_email(to_emails, patente, pdf_buffer, date_str, img_salida_b64, img_entrada_b64, event_id_in, is_test=False):
    recipients = [e.strip() for e in to_emails if e.strip()]
    if not recipients: return False, "Sin destinatarios"
    
    subject = f"{'🧪 TEST SMTP:' if is_test else '🚨 ALERTA SEGURIDAD:'} {patente} - {date_str}"
    
    html = f"""<html><body style="font-family:Arial;padding:20px;"><div style="max-width:600px;margin:0 auto;border:1px solid #ccc;">
    <div style="background:#ef4444;color:white;padding:15px;text-align:center;"><h2>⚠️ INCIDENTE DETECTADO</h2></div>
    <div style="padding:20px;text-align:center;"><p>{patente} salió con escalera y regresó sin ella.</p><p>{date_str}</p>
    <table width="100%"><tr>
    <td align="center"><div style="color:#10b981;font-weight:bold;">SALIDA (Con) →</div><img src="cid:img_salida" style="width:200px;border:2px solid #10b981;"></td>
    <td align="center"><div style="color:#ef4444;font-weight:bold;">← ENTRADA (Sin)</div><img src="cid:img_entrada" style="width:200px;border:2px solid #ef4444;"></td>
    </tr></table><br><a href="{DASHBOARD_BASE_URL}/forence?id={event_id_in}" style="background:#dc2626;color:white;padding:10px;text-decoration:none;">📺 VER VIDEO</a></div></div></body></html>"""
    
    # Preparar imágenes para el sender
    images = []
    if img_salida_b64: images.append(('img_salida', img_salida_b64))
    if img_entrada_b64: images.append(('img_entrada', img_entrada_b64))
    
    # IMPORTANTE: El sender actual no soporta adjuntos PDF arbitrarios en la función simplificada.
    # Si el PDF es crítico, habría que actualizar email_sender.py.
    # Por ahora, enviamos la alerta visual que es lo más importante.
    
    return send_email_via_smtp(recipients, subject, html, images)

def send_judge_correction_email(patente, date_str, img_combined_b64, llm_reason):
    recipient = SMTP_CONFIG.get('admin_email')
    if not recipient: return False
    
    subject = f"⚖️ JUEZ AI: Falso Positivo Corregido - {patente}"
    
    html = f"""<html><body style="font-family:Arial;padding:20px;background:#f4f4f5;"><div style="max-width:600px;margin:0 auto;background:white;border-radius:8px;padding:20px;">
        <div style="background:#2563eb;color:white;padding:10px;text-align:center;"><h2>⚖️ INTERVENCIÓN DEL JUEZ IA</h2></div>
        <p><strong>Evento:</strong> {patente} - {date_str}</p>
        <p style="background:#dcfce7;padding:10px;">✅ <strong>Juez LLM:</strong> Detectó la escalera visualmente.</p>
        <p><strong>Motivo IA:</strong> {llm_reason}</p>
        <div style="text-align:center;"><img src="cid:img_evidence" style="width:100%;"></div>
    </div></body></html>"""
    
    images = []
    if img_combined_b64: images.append(('img_evidence', img_combined_b64))

    return send_email_via_smtp([recipient], subject, html, images)