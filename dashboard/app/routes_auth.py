from typing import Optional
from fastapi import APIRouter, Request, Form, Response
from fastapi.responses import RedirectResponse, HTMLResponse, JSONResponse
from app.config import templates, get_db_connection
from psycopg2.extras import RealDictCursor

router = APIRouter()

def get_user_from_db(username: str):
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM users WHERE username = %s", (username,))
            return cur.fetchone()
    finally:
        conn.close()

def update_password_in_db(username: str, new_password: str):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE users SET password_hash = %s WHERE username = %s", (new_password, username))
            conn.commit()
            return True
    except Exception as e:
        print(f"Error updating password: {e}")
        return False
    finally:
        conn.close()

@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: Optional[str] = "/"):
    return templates.TemplateResponse("login.html", {"request": request, "next_url": next})

@router.post("/login")
async def login_action(request: Request, username: str = Form(...), password: str = Form(...), next: str = Form("/")):
    user = get_user_from_db(username)

    # NOTA: En producción idealmente usar hashing seguro (bcrypt), aquí usamos texto plano temporalmente migrando de hardcoded
    if user and user['password_hash'] == password:
        request.session["user"] = username
        request.session["is_admin"] = user['is_admin']
        
        # Evitar redirección a "None" string si viene del form
        url = next if next and next != "None" else "/"
        return RedirectResponse(url=url, status_code=303)
    
    return templates.TemplateResponse("login.html", {
        "request": request, 
        "error": "Credenciales inválidas", 
        "next_url": next
    })

@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)

# --- API DE USUARIOS ---

@router.get("/api/users")
async def list_users(request: Request):
    user = request.session.get("user")
    is_admin = request.session.get("is_admin", False)
    
    if not user or not is_admin:
        return JSONResponse({"error": "Unauthorized"}, status_code=403)
        
    conn = get_db_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT id, username, is_admin FROM users ORDER BY id")
            users = cur.fetchall()
        return users
    finally:
        conn.close()

@router.post("/api/users/change_password")
async def admin_change_password(request: Request):
    user = request.session.get("user")
    is_admin = request.session.get("is_admin", False)
    
    if not user or not is_admin:
        return JSONResponse({"error": "Unauthorized"}, status_code=403)
    
    data = await request.json()
    target_username = data.get("username")
    new_password = data.get("new_password")
    
    if not target_username or not new_password:
        return JSONResponse({"error": "Missing data"}, status_code=400)
        
    if update_password_in_db(target_username, new_password):
        return {"success": True}
    else:
        return JSONResponse({"error": "Failed to update"}, status_code=500)

@router.post("/api/profile/change_password")
async def self_change_password(request: Request):
    user = request.session.get("user")
    
    if not user:
        return JSONResponse({"error": "Unauthorized"}, status_code=403)
    
    data = await request.json()
    new_password = data.get("new_password")
    
    if not new_password:
        return JSONResponse({"error": "Missing password"}, status_code=400)
        
    if update_password_in_db(user, new_password):
        return {"success": True}
    else:
        return JSONResponse({"error": "Failed to update"}, status_code=500)