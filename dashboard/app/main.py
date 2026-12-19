import asyncio
import sys
import os
import codecs

# --- FIX: FORZAR UTF-8 (Soporte para Ñ y acentos) ---
# Esto soluciona el error 'ascii codec can't encode character'
# sin importar si usas el start.sh o lo ejecutas directo.
try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except AttributeError:
    # Fallback para entornos antiguos o restringidos
    if sys.stdout.encoding != 'utf-8':
        sys.stdout = codecs.getwriter("utf-8")(sys.stdout.detach())
    if sys.stderr.encoding != 'utf-8':
        sys.stderr = codecs.getwriter("utf-8")(sys.stderr.detach())
# ----------------------------------------------------

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import STATIC_DIR
from app.database import ensure_alert_log_table
from app.background import vigilance_loop

# Importación de routers modulares
from app import routes_events, routes_config, routes_forensic, routes_data, routes_auth, routes_maintenance

app = FastAPI(title="Dashboard Pro vFinal 3.0")

# --- MIDDLEWARE ---
@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    # Excepciones de autenticación
    if request.url.path.startswith("/static") or request.url.path in ["/login", "/docs", "/openapi.json"]:
        return await call_next(request)
    
    # Verificación de sesión
    try:
        user = request.session.get("user")
    except AssertionError: 
        return RedirectResponse(url="/login", status_code=303)
        
    if not user: 
        next_url = request.url.path
        if request.url.query:
            next_url += f"?{request.url.query}"
        return RedirectResponse(url=f"/login?next={next_url}", status_code=303)
        
    response = await call_next(request)
    # Evitar caché en respuestas autenticadas
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response

# En produccion definir SESSION_SECRET_KEY en .env; sin ella se usa un secreto efimero por arranque.
app.add_middleware(SessionMiddleware, secret_key=os.getenv("SESSION_SECRET_KEY") or os.urandom(32).hex(), max_age=None, same_site="lax", https_only=False)

# --- RECURSOS ESTÁTICOS ---
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# --- REGISTRO DE RUTAS ---
app.include_router(routes_auth.router)         # Login/Logout
app.include_router(routes_events.router)       # KPIs y Eventos
app.include_router(routes_config.router)       # Reportes Diarios y Estado
app.include_router(routes_data.router)         # Datos Pesados (Status Returns)
app.include_router(routes_forensic.router)     # Videos y Forense
app.include_router(routes_maintenance.router)  # Herramientas de Limpieza y Juez IA

# --- EVENTOS DE INICIO ---
@app.on_event("startup")
async def startup():
    ensure_alert_log_table()
    # Iniciar Loop de Vigilancia en segundo plano
    asyncio.create_task(vigilance_loop())

if __name__ == "__main__":
    import uvicorn
    # Al ejecutar directo, uvicorn tomará la configuración de sys.stdout de arriba
    uvicorn.run(app, host="0.0.0.0", port=8051)