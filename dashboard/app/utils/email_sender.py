import smtplib
import logging
import base64
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from email.header import Header
from email.utils import formataddr
from app.config import SMTP_CONFIG

# Logger seguro para evitar crash al imprimir errores de codificación
def safe_log_error(msg):
    try: logging.error(msg)
    except: pass

def send_email_via_smtp(recipients_list, subject, html_body, images=None):
    if not recipients_list: return False, "Lista vacía"

    try: logging.info(f"📧 Enviando email: {subject}")
    except: logging.info("📧 Enviando email (asunto especial)")

    msg = MIMEMultipart('related')
    msg['Subject'] = Header(subject, 'utf-8')
    msg['From'] = formataddr((str(Header("Escalera AI", 'utf-8')), SMTP_CONFIG['user']))
    msg['To'] = ", ".join(recipients_list)
    msg.attach(MIMEText(html_body, 'html', 'utf-8'))

    if images:
        for cid, b64 in images:
            try:
                img = MIMEImage(base64.b64decode(b64))
                img.add_header('Content-ID', f'<{cid}>')
                msg.attach(img)
            except: pass

    try:
        user = SMTP_CONFIG['user']
        password = SMTP_CONFIG['password']

        if str(SMTP_CONFIG['port']) == "465":
            s = smtplib.SMTP_SSL(SMTP_CONFIG['server'], SMTP_CONFIG['port'])
        else:
            s = smtplib.SMTP(SMTP_CONFIG['server'], SMTP_CONFIG['port'])
            s.starttls()

        # --- FIX DEFINITIVO PARA LA CONTRASEÑA ---
        # Si la contraseña tiene caracteres no-ascii (ñ), smtplib.login fallará
        # al intentar convertirla a ascii.
        # Solución: Pasarla ya codificada como string 'latin-1' que preserva los bytes.
        try:
            # Intento normal
            s.login(user, password)
        except UnicodeEncodeError:
            # Si falla, forzamos el modo compatible
            # Esto convierte la "ñ" en bytes y luego la disfraza de caracteres latinos
            # para que smtplib la acepte y la envíe tal cual al servidor.
            safe_password = password.encode('utf-8').decode('latin-1')
            s.login(user, safe_password)
        # -----------------------------------------

        s.sendmail(user, recipients_list, msg.as_string())
        s.quit()
        return True, "Enviado correctamente"

    except Exception as e:
        err_msg = str(e)
        safe_log_error(f"❌ Error SMTP: {err_msg}")
        return False, err_msg