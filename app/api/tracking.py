"""
API трекинга курьеров в реальном времени.

Два режима работы курьера:
  1. GPS-режим   — браузер берёт координаты через navigator.geolocation
  2. Симуляция   — курьер управляет виртуальным движением на своей странице

Позиция хранится В БД (таблица courier_positions) + кэш в памяти для скорости.
При перезапуске сервера позиции восстанавливаются из БД.

Диспетчер и клиент получают позиции через WebSocket /api/tracking/ws — без polling.
HTTP-эндпоинты GET /positions остаются как fallback.
"""
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db, SessionLocal
from app.services.auth_service import get_current_user, get_current_user_ws
from app.models.user import UserRole
from app.models.order import Order, OrderStatus
from app.models.courier_position import CourierPosition


# ── WebSocket менеджер ────────────────────────────────────────
class _ConnectionManager:
    """Хранит активные WebSocket-соединения и рассылает обновления."""

    def __init__(self):
        self._connections: List[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._connections.append(ws)

    def disconnect(self, ws: WebSocket):
        if ws in self._connections:
            self._connections.remove(ws)

    async def broadcast(self, data: dict):
        dead = []
        for ws in self._connections:
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


ws_manager = _ConnectionManager()

router = APIRouter(prefix="/api/tracking", tags=["tracking"])

# ── Кэш позиций в памяти (для быстрого чтения) ───────────────
# { courier_id: { lat, lon, order_id, speed, heading, mode, updated_at, ... } }
_positions: Dict[int, Dict[str, Any]] = {}


def _pos_to_dict(p: CourierPosition) -> Dict[str, Any]:
    """Конвертирует запись БД в словарь для ответа API."""
    return {
        "courier_id":   p.courier_id,
        "courier_name": p.courier_name,
        "lat":          p.lat,
        "lon":          p.lon,
        "order_id":     p.order_id,
        "speed":        p.speed,
        "heading":      p.heading,
        "mode":         p.mode,
        "progress":     p.progress,
        "dist_done":    p.dist_done,
        "dist_left":    p.dist_left,
        "eta_sec":      p.eta_sec,
        "updated_at":   p.updated_at.isoformat() if p.updated_at else None,
        "active":       p.active,
    }


def _load_from_db(db: Session) -> None:
    """Загружает активные позиции из БД в кэш (при холодном старте)."""
    rows = db.query(CourierPosition).filter(CourierPosition.active == True).all()
    for row in rows:
        _positions[row.courier_id] = _pos_to_dict(row)




async def broadcast_order_update(order_id: int, status: str, client_id: int = None):
    """Рассылает обновление статуса заказа всем подключённым WS клиентам."""
    await ws_manager.broadcast({
        "type":      "order_status_update",
        "order_id":  order_id,
        "status":    status,
        "client_id": client_id,
    })

class LocationUpdate(BaseModel):
    """Обновление позиции от курьера."""
    lat:      float
    lon:      float
    order_id: Optional[int]  = None
    speed:    Optional[float] = 0.0
    heading:  Optional[float] = 0.0
    mode:     str = "simulation"
    progress: Optional[float] = 0.0
    dist_done: Optional[float] = 0.0
    dist_left: Optional[float] = 0.0
    eta_sec:   Optional[float] = None


class SimControl(BaseModel):
    """Команда управления симуляцией от курьера."""
    order_id:   int
    action:     str    # "start" | "pause" | "stop" | "complete"
    speed_mult: int = 3


# ── POST /update — курьер отправляет свою позицию ────────────
@router.post("/update")
async def update_position(
    data:    LocationUpdate,
    request: Request,
    db:      Session = Depends(get_db),
):
    """
    Курьер отправляет текущую позицию (GPS или симуляция).
    Сохраняется в БД и в кэш памяти — виден всем браузерам.
    """
    user = get_current_user(request, db)
    if not user or user.role != UserRole.COURIER:
        raise HTTPException(403, "Только для курьеров")

    now = datetime.now(timezone.utc)

    # Обновляем или создаём запись в БД
    record = db.query(CourierPosition).filter(
        CourierPosition.courier_id == user.id
    ).first()

    if record:
        record.lat          = data.lat
        record.lon          = data.lon
        record.order_id     = data.order_id
        record.speed        = data.speed or 0.0
        record.heading      = data.heading or 0.0
        record.mode         = data.mode
        record.progress     = data.progress or 0.0
        record.dist_done    = data.dist_done or 0.0
        record.dist_left    = data.dist_left or 0.0
        record.eta_sec      = data.eta_sec
        record.active       = True
        record.updated_at   = now
        record.courier_name = user.full_name
    else:
        record = CourierPosition(
            courier_id  = user.id,
            courier_name= user.full_name,
            order_id    = data.order_id,
            lat         = data.lat,
            lon         = data.lon,
            speed       = data.speed or 0.0,
            heading     = data.heading or 0.0,
            mode        = data.mode,
            progress    = data.progress or 0.0,
            dist_done   = data.dist_done or 0.0,
            dist_left   = data.dist_left or 0.0,
            eta_sec     = data.eta_sec,
            active      = True,
            updated_at  = now,
        )
        db.add(record)

    # Сохраняем историю позиции каждые ~10 сек
    try:
        from app.models.courier_location_history import CourierLocationHistory
        last_hist = db.query(CourierLocationHistory).filter(
            CourierLocationHistory.courier_id == user.id
        ).order_by(CourierLocationHistory.id.desc()).first()
        if not last_hist or (now - last_hist.recorded_at.replace(tzinfo=timezone.utc)).total_seconds() >= 10:
            db.add(CourierLocationHistory(
                courier_id=user.id, order_id=data.order_id,
                lat=data.lat, lon=data.lon, speed=data.speed or 0,
            ))
    except Exception:
        pass

    db.commit()

    # Обновляем кэш
    pos_dict = _pos_to_dict(record)
    _positions[user.id] = pos_dict

    # Рассылаем обновление всем подключённым по WebSocket
    await ws_manager.broadcast({"type": "position_update", "position": pos_dict})

    return {"ok": True}


# ── DELETE /stop — курьер завершил смену ─────────────────────
@router.delete("/stop")
def stop_tracking(request: Request, db: Session = Depends(get_db)):
    """Курьер останавливает трансляцию позиции."""
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(403, "Требуется авторизация")

    record = db.query(CourierPosition).filter(
        CourierPosition.courier_id == user.id
    ).first()
    if record:
        record.active = False
        db.commit()

    if user.id in _positions:
        _positions[user.id]["active"] = False

    return {"ok": True}


# ── GET /positions — все активные курьеры (для карты) ────────
@router.get("/positions")
def get_all_positions(request: Request, db: Session = Depends(get_db)):
    """
    Возвращает позиции всех активных курьеров.
    Если кэш пустой — загружает из БД (после перезапуска сервера).
    """
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Требуется авторизация")

    # Холодный старт — заполняем кэш из БД
    if not _positions:
        _load_from_db(db)

    result = []
    for courier_id, pos in _positions.items():
        if not pos.get("active"):
            continue

        if user.role == UserRole.CLIENT:
            order = db.query(Order).filter(
                Order.client_id == user.id,
                Order.courier_id == courier_id,
                Order.status == OrderStatus.IN_PROGRESS,
            ).first()
            if not order:
                continue

        result.append(pos)

    return result


# ── GET /position/{order_id} — позиция для конкретного заказа
@router.get("/position/{order_id}")
def get_position_for_order(
    order_id: int,
    request:  Request,
    db:       Session = Depends(get_db),
):
    """Позиция курьера назначенного на конкретный заказ."""
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order:
        raise HTTPException(404, "Заказ не найден")

    user = get_current_user(request, db)
    if user and user.role == UserRole.CLIENT and order.client_id != user.id:
        raise HTTPException(403, "Нет доступа")

    if not order.courier_id:
        return {"active": False, "reason": "Курьер не назначен"}

    # Сначала ищем в кэше
    pos = _positions.get(order.courier_id)

    # Если кэш пустой — читаем из БД
    if not pos:
        record = db.query(CourierPosition).filter(
            CourierPosition.courier_id == order.courier_id
        ).first()
        if record:
            pos = _pos_to_dict(record)
            if pos.get("active"):
                _positions[order.courier_id] = pos

    if not pos or not pos.get("active"):
        return {"active": False, "reason": "Курьер не в сети"}

    return pos


# ── GET /couriers_status — онлайн/офлайн курьеров ────────────
@router.get("/couriers_status")
def get_couriers_status(request: Request, db: Session = Depends(get_db)):
    """Возвращает список курьеров с пометкой онлайн/офлайн (для диспетчера)."""
    from app.models.user import User
    from datetime import timedelta

    user = get_current_user(request, db)
    if not user or user.role != UserRole.DISPATCHER:
        raise HTTPException(403, "Только для диспетчеров")

    couriers = db.query(User).filter(User.role == UserRole.COURIER).all()
    now      = datetime.now(timezone.utc)
    result   = []

    for c in couriers:
        pos      = db.query(CourierPosition).filter(CourierPosition.courier_id == c.id).first()
        online   = False
        last_seen = None
        order_id  = None

        if pos and pos.updated_at:
            updated = pos.updated_at
            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
            diff   = (now - updated).total_seconds()
            online = diff < 120 and bool(pos.active)
            last_seen = pos.updated_at.isoformat()
            order_id  = pos.order_id

        result.append({
            "id":        c.id,
            "full_name": c.full_name,
            "username":  c.username,
            "online":    online,
            "last_seen": last_seen,
            "order_id":  order_id,
        })

    return result


# ── WebSocket /ws — live-позиции без polling ──────────────────
@router.websocket("/ws")
async def tracking_websocket(websocket: WebSocket):
    """
    Клиент/диспетчер подключается и сразу получает все активные позиции.
    Далее сервер пушит обновления при каждом POST /update от курьера.
    Курьер НЕ должен подключаться сюда — он шлёт POST /update.
    """
    db = SessionLocal()
    try:
        user = get_current_user_ws(dict(websocket.cookies), db)
        if not user:
            await websocket.close(code=4001, reason="Требуется авторизация")
            return

        await ws_manager.connect(websocket)

        # Загружаем кэш из БД если пустой (холодный старт)
        if not _positions:
            _load_from_db(db)

        # Отправляем текущее состояние при подключении
        active = [p for p in _positions.values() if p.get("active")]
        await websocket.send_json({"type": "init", "positions": active})

        # Держим соединение — клиент может слать "ping"
        while True:
            try:
                msg = await websocket.receive_text()
                if msg == "ping":
                    await websocket.send_text("pong")
            except WebSocketDisconnect:
                break
    finally:
        ws_manager.disconnect(websocket)
        db.close()
