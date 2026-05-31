"""API складов — список, создание, редактирование."""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.database import get_db
from app.models.warehouse import Warehouse
from app.models.user import UserRole
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/api/warehouses", tags=["warehouses"])


def _check_dispatcher(request, db):
    user = get_current_user(request, db)
    if not user or user.role != UserRole.DISPATCHER:
        raise HTTPException(403, "Только для диспетчеров")
    return user


class WarehouseCreate(BaseModel):
    name:    str
    address: str
    lat:     float
    lon:     float


@router.get("/")
def list_warehouses(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401)
    warehouses = db.query(Warehouse).filter(Warehouse.is_active == True).all()
    if user.role != UserRole.DISPATCHER:
        return [{"id": w.id, "name": w.name, "address": w.address,
                 "lat": w.lat, "lon": w.lon} for w in warehouses]
    return warehouses


@router.post("/", status_code=201)
def create_warehouse(data: WarehouseCreate, request: Request, db: Session = Depends(get_db)):
    _check_dispatcher(request, db)
    w = Warehouse(**data.model_dump())
    db.add(w)
    db.commit()
    db.refresh(w)
    return w


@router.get("/{wh_id}")
def get_warehouse(wh_id: int, request: Request, db: Session = Depends(get_db)):
    _check_dispatcher(request, db)
    w = db.query(Warehouse).filter(Warehouse.id == wh_id).first()
    if not w:
        raise HTTPException(404, "Склад не найден")
    return w


@router.put("/{wh_id}")
def update_warehouse(wh_id: int, data: WarehouseCreate, request: Request, db: Session = Depends(get_db)):
    _check_dispatcher(request, db)
    w = db.query(Warehouse).filter(Warehouse.id == wh_id).first()
    if not w:
        raise HTTPException(404, "Склад не найден")
    for k, v in data.model_dump().items():
        setattr(w, k, v)
    db.commit()
    db.refresh(w)
    return w


@router.delete("/{wh_id}", status_code=204)
def delete_warehouse(wh_id: int, request: Request, db: Session = Depends(get_db)):
    _check_dispatcher(request, db)
    w = db.query(Warehouse).filter(Warehouse.id == wh_id).first()
    if not w:
        raise HTTPException(404, "Склад не найден")
    w.is_active = False
    db.commit()
