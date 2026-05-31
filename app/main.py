"""Главный модуль FastAPI с авторизацией и тремя ролями."""
import os
from fastapi import FastAPI, Request, Depends
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.api import orders, routes, analytics, ml, auth, tracking, notifications, warehouses
from app.services.auth_service import get_current_user
from app.models.user import UserRole

os.makedirs("app/static/css",       exist_ok=True)
os.makedirs("app/static/js",        exist_ok=True)
os.makedirs("app/static/templates", exist_ok=True)

app = FastAPI(title=settings.APP_NAME, version="1.0.0")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/static/templates")


@app.on_event("startup")
async def startup_event():
    """Запускаем фоновые задачи при старте."""
    import asyncio
    from app.services.watchdog_service import watchdog_loop
    asyncio.create_task(watchdog_loop(get_db))


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    """Favicon — иконка вкладки браузера."""
    from fastapi.responses import Response
    # SVG иконка грузовика
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">
  <rect width="32" height="32" rx="6" fill="#111"/>
  <text x="16" y="23" font-size="18" text-anchor="middle" fill="white">🚲</text>
</svg>"""
    return Response(content=svg, media_type="image/svg+xml")

# Регистрируем роутеры
app.include_router(auth.router)
app.include_router(orders.router)
app.include_router(routes.router)
app.include_router(analytics.router)
app.include_router(ml.router)
app.include_router(tracking.router)
app.include_router(notifications.router)
app.include_router(warehouses.router)


def _ctx(request: Request, db: Session) -> dict:
    """Базовый контекст шаблона — добавляет текущего пользователя."""
    user = get_current_user(request, db)
    return {
        "request": request,
        "current_user": {
            "id": user.id, "username": user.username,
            "full_name": user.full_name, "role": user.role.value,
        } if user else None,
    }


# ── Авторизация ──────────────────────────────────────────────
@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("login.html", {"request": request})

@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return templates.TemplateResponse("register.html", {"request": request})

@app.get("/logout")
async def logout_redirect():
    return RedirectResponse("/login")


# ── Диспетчер ────────────────────────────────────────────────
@app.get("/dispatcher", response_class=HTMLResponse)
async def dispatcher_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user or user.role != UserRole.DISPATCHER:
        return RedirectResponse("/login?next=/dispatcher")
    return templates.TemplateResponse("dispatcher.html", _ctx(request, db))


# ── Курьер ───────────────────────────────────────────────────
@app.get("/courier", response_class=HTMLResponse)
async def courier_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user or user.role != UserRole.COURIER:
        return RedirectResponse("/login?next=/courier")
    return templates.TemplateResponse("courier.html", _ctx(request, db))


# ── Клиент ───────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def client_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login")
    if user.role == UserRole.DISPATCHER:
        return RedirectResponse("/dispatcher")
    if user.role == UserRole.COURIER:
        return RedirectResponse("/courier")
    return templates.TemplateResponse("client.html", _ctx(request, db))


# ── Аналитика (только диспетчер) ─────────────────────────────
@app.get("/analytics", response_class=HTMLResponse)
async def analytics_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user or user.role != UserRole.DISPATCHER:
        return RedirectResponse("/login")
    return templates.TemplateResponse("analytics.html", _ctx(request, db))


# ── О системе (публичная) ────────────────────────────────────
@app.get("/about", response_class=HTMLResponse)
async def about_page(request: Request, db: Session = Depends(get_db)):
    return templates.TemplateResponse("about.html", _ctx(request, db))


# ── Профиль диспетчера ───────────────────────────────────────
@app.get("/profile", response_class=HTMLResponse)
async def profile_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user or user.role != UserRole.DISPATCHER:
        return RedirectResponse("/login")
    return templates.TemplateResponse("profile.html", _ctx(request, db))

