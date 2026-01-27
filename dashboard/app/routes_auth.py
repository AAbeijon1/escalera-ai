from typing import Optional
from fastapi import APIRouter, Request, Form
from fastapi.responses import RedirectResponse, HTMLResponse
from app.config import templates

router = APIRouter()

@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, next: Optional[str] = "/"):
    return templates.TemplateResponse("login.html", {"request": request, "next_url": next})

@router.post("/login")
async def login_action(request: Request, username: str = Form(...), password: str = Form(...), next: str = Form("/")):
    # Usuarios permitidos (Hardcoded por seguridad simple)
    VALID_USERS = {
        "Istorming": "Istorming",
        "NetandWork": "NetandWork"
    }

    if username in VALID_USERS and VALID_USERS[username] == password:
        request.session["user"] = username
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