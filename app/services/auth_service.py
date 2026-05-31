"""
Сервис авторизации.
Хэширование паролей через hashlib+secrets (без внешних зависимостей).
Сессии через подписанные cookies (itsdangerous).
"""
import hashlib
import hmac
import os
import secrets
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Request, HTTPException, status
from fastapi.responses import Response
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from sqlalchemy.orm import Session

from app.config import settings
from app.models.user import User, UserRole


# ── Сериализатор для подписанных cookies ──────────────────────
_serializer = URLSafeTimedSerializer(settings.SECRET_KEY)
COOKIE_NAME = "ds_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 дней


# ══════════════════════════════════════════════════════════════
# ХЭШИРОВАНИЕ ПАРОЛЕЙ
# ══════════════════════════════════════════════════════════════

def hash_password(password: str) -> str:
    """Хэшируем пароль с солью через sha256."""
    salt = secrets.token_hex(16)
    h    = hashlib.sha256((salt + password + settings.SECRET_KEY).encode()).hexdigest()
    return f"{salt}${h}"


def verify_password(password: str, password_hash: str) -> bool:
    """Проверяем пароль."""
    try:
        salt, h = password_hash.split("$", 1)
        expected = hashlib.sha256((salt + password + settings.SECRET_KEY).encode()).hexdigest()
        return hmac.compare_digest(expected, h)
    except Exception:
        return False


# ══════════════════════════════════════════════════════════════
# СЕССИИ
# ══════════════════════════════════════════════════════════════

def create_session_cookie(response: Response, user_id: int, role: str):
    """Создаёт подписанную сессию в cookie."""
    payload = {"uid": user_id, "role": role}
    token   = _serializer.dumps(payload)
    response.set_cookie(
        key=COOKIE_NAME, value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,  # недоступно из JS — защита от XSS
        samesite="lax",
    )


def clear_session_cookie(response: Response):
    response.delete_cookie(COOKIE_NAME)


def get_session(request: Request) -> Optional[dict]:
    """Читает и проверяет сессию из cookie. Возвращает payload или None."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        payload = _serializer.loads(token, max_age=SESSION_MAX_AGE)
        return payload
    except (BadSignature, SignatureExpired):
        return None


# ══════════════════════════════════════════════════════════════
# ПОЛУЧЕНИЕ ТЕКУЩЕГО ПОЛЬЗОВАТЕЛЯ
# ══════════════════════════════════════════════════════════════

def get_current_user_ws(cookies: dict, db: Session) -> Optional[User]:
    """Читает сессию из cookies WebSocket-соединения."""
    token = cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        payload = _serializer.loads(token, max_age=SESSION_MAX_AGE)
        return db.query(User).filter(User.id == payload["uid"], User.is_active == True).first()
    except (BadSignature, SignatureExpired):
        return None


def get_current_user(request: Request, db: Session) -> Optional[User]:
    """Возвращает текущего пользователя по сессии или None."""
    session = get_session(request)
    if not session:
        return None
    user = db.query(User).filter(User.id == session["uid"], User.is_active == True).first()
    return user


def require_user(request: Request, db: Session) -> User:
    """Требует авторизованного пользователя (любой роли)."""
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Требуется авторизация")
    return user


def require_role(request: Request, db: Session, *roles: UserRole) -> User:
    """Требует конкретную роль."""
    user = require_user(request, db)
    if user.role not in roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Недостаточно прав")
    return user


# ══════════════════════════════════════════════════════════════
# ВСПОМОГАТЕЛЬНЫЕ
# ══════════════════════════════════════════════════════════════

def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
    """Проверяет логин/пароль. Возвращает пользователя или None."""
    user = db.query(User).filter(User.username == username, User.is_active == True).first()
    if not user:
        return None
    if not verify_password(password, user.password_hash):
        return None
    user.last_login = datetime.now(timezone.utc)
    db.commit()
    return user


def create_default_users(db: Session):
    """Создаёт тестовых пользователей при первом запуске."""
    defaults = [
        {"username": "dispatcher1", "email": "dispatcher@delivery.kz",
         "full_name": "Алия Бекова", "password": "disp123", "role": UserRole.DISPATCHER},
        {"username": "courier1",    "email": "courier1@delivery.kz",
         "full_name": "Данияр Сейтов", "password": "courier123", "role": UserRole.COURIER},
        {"username": "courier2",    "email": "courier2@delivery.kz",
         "full_name": "Марат Жаксыбеков", "password": "courier123", "role": UserRole.COURIER},
        {"username": "client1",     "email": "client1@example.kz",
         "full_name": "Айгерим Нурланова", "password": "client123", "role": UserRole.CLIENT},
        {"username": "client2",     "email": "client2@example.kz",
         "full_name": "Тимур Ахметов", "password": "client123", "role": UserRole.CLIENT},
    ]
    for d in defaults:
        exists = db.query(User).filter(User.username == d["username"]).first()
        if not exists:
            user = User(
                username=d["username"], email=d["email"],
                full_name=d["full_name"], role=d["role"],
                password_hash=hash_password(d["password"]),
            )
            db.add(user)
    db.commit()
    print("OK: Тестовые пользователи созданы")
    print("   dispatcher1 / disp123")
    print("   courier1    / courier123")
    print("   client1     / client123")
