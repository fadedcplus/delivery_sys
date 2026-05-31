"""API авторизации: login, logout, register, профиль."""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session
from pydantic import BaseModel, EmailStr

from app.database import get_db
from app.models.user import User, UserRole
from app.services.auth_service import (
    authenticate_user, create_session_cookie, clear_session_cookie,
    get_current_user, hash_password
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username:  str
    email:     EmailStr
    full_name: str
    password:  str
    phone:     str = ""


class ProfileUpdate(BaseModel):
    full_name: Optional[str] = None
    phone:     Optional[str] = None
    password:  Optional[str] = None


@router.post("/login")
def login(data: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = authenticate_user(db, data.username, data.password)
    if not user:
        raise HTTPException(401, "Неверный логин или пароль")
    create_session_cookie(response, user.id, user.role.value)
    return {"id": user.id, "username": user.username,
            "full_name": user.full_name, "role": user.role.value, "email": user.email}


@router.post("/logout")
def logout(response: Response):
    clear_session_cookie(response)
    return {"ok": True}


@router.post("/register")
def register(data: RegisterRequest, response: Response, db: Session = Depends(get_db)):
    if db.query(User).filter(User.username == data.username).first():
        raise HTTPException(400, "Логин уже занят")
    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(400, "Email уже используется")
    user = User(
        username=data.username, email=data.email,
        full_name=data.full_name, phone=data.phone,
        role=UserRole.CLIENT, password_hash=hash_password(data.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    create_session_cookie(response, user.id, user.role.value)
    return {"id": user.id, "username": user.username, "role": user.role.value}


@router.get("/me")
def get_me(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Не авторизован")
    return {"id": user.id, "username": user.username, "full_name": user.full_name,
            "role": user.role.value, "email": user.email, "phone": user.phone}


@router.put("/me")
def update_profile(data: ProfileUpdate, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Требуется авторизация")
    if data.full_name:
        user.full_name = data.full_name.strip()
    if data.phone is not None:
        user.phone = data.phone.strip() or None
    if data.password:
        if len(data.password) < 6:
            raise HTTPException(400, "Пароль минимум 6 символов")
        user.password_hash = hash_password(data.password)
    db.commit()
    db.refresh(user)
    return {"ok": True, "full_name": user.full_name, "phone": user.phone}


@router.get("/couriers")
def list_couriers(request: Request, db: Session = Depends(get_db)):
    """Список активных курьеров (для диспетчера)."""
    user = get_current_user(request, db)
    if not user or user.role != UserRole.DISPATCHER:
        raise HTTPException(403)
    couriers = db.query(User).filter(
        User.role == UserRole.COURIER, User.is_active == True
    ).all()
    return [{"id": c.id, "full_name": c.full_name, "username": c.username,
             "phone": c.phone} for c in couriers]
