"""API заказов — клиент создаёт, диспетчер назначает, курьер доставляет."""
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from datetime import datetime, timezone, timedelta

from app.database import get_db
from app.models.order import Order, OrderStatus
from app.models.user import User, UserRole
from app.schemas.order import OrderCreate, OrderUpdate, OrderResponse
from app.services.auth_service import get_current_user
from app.services.event_service import on_status_changed, on_courier_assigned, notify, log_history

router = APIRouter(prefix="/api/orders", tags=["orders"])


def _user(request: Request, db: Session) -> Optional[User]:
    return get_current_user(request, db)


@router.get("/", response_model=List[OrderResponse])
def list_orders(
    request:   Request,
    status:    Optional[OrderStatus] = Query(None),
    search:    Optional[str]         = Query(None),
    date_from: Optional[str]         = Query(None),
    date_to:   Optional[str]         = Query(None),
    courier_id: Optional[int]        = Query(None),
    limit:     int = Query(50, le=200),
    offset:    int = Query(0),
    db: Session = Depends(get_db),
):
    user = _user(request, db)
    q    = db.query(Order)

    if user:
        if user.role == UserRole.CLIENT:
            q = q.filter(Order.client_id == user.id)
        elif user.role == UserRole.COURIER:
            q = q.filter(Order.courier_id == user.id)
        elif user.role == UserRole.DISPATCHER:
            # Скрываем ML-данные (синтетические заказы без клиента)
            q = q.filter(Order.client_id != None)

    if status:
        q = q.filter(Order.status == status)
    if courier_id:
        q = q.filter(Order.courier_id == courier_id)

    if search:
        like = f"%{search}%"
        q = q.filter(
            Order.origin_address.ilike(like) |
            Order.destination_address.ilike(like)
        )

    if date_from:
        try:
            dt = datetime.strptime(date_from, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            q  = q.filter(Order.created_at >= dt)
        except ValueError:
            pass

    if date_to:
        try:
            dt = datetime.strptime(date_to, "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, tzinfo=timezone.utc)
            q  = q.filter(Order.created_at <= dt)
        except ValueError:
            pass

    return q.order_by(Order.created_at.desc()).offset(offset).limit(limit).all()


@router.post("/", response_model=OrderResponse, status_code=201)
def create_order(order_data: OrderCreate, request: Request, db: Session = Depends(get_db)):
    user = _user(request, db)

    if order_data.desired_delivery_time:
        dt = order_data.desired_delivery_time
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0)
        if dt < tomorrow:
            raise HTTPException(400, "Доставка возможна минимум на следующий день.")
        if dt.hour < 8:
            raise HTTPException(400, "Время доставки не раньше 08:00.")
        if dt.hour >= 20:
            raise HTTPException(400, "Время доставки не позже 20:00.")

    order = Order(**order_data.model_dump())
    if user:
        order.client_id = user.id
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(order_id: int, request: Request, db: Session = Depends(get_db)):
    o = db.query(Order).filter(Order.id == order_id).first()
    if not o:
        raise HTTPException(404, "Заказ не найден")
    user = _user(request, db)
    if user and user.role == UserRole.CLIENT and o.client_id != user.id:
        raise HTTPException(403, "Нет доступа")
    return o


@router.put("/{order_id}", response_model=OrderResponse)
def update_order(order_id: int, update: OrderUpdate, request: Request, db: Session = Depends(get_db)):
    o = db.query(Order).filter(Order.id == order_id).first()
    if not o:
        raise HTTPException(404, "Заказ не найден")

    user       = _user(request, db)
    old_status = o.status

    if user and user.role == UserRole.COURIER:
        if o.courier_id != user.id:
            raise HTTPException(403, "Нет доступа")
        if update.status:
            o.status = update.status
        if update.actual_duration_min is not None:
            o.actual_duration_min = update.actual_duration_min
    else:
        for field, val in update.model_dump(exclude_none=True).items():
            setattr(o, field, val)

    if update.status and update.status != old_status:
        on_status_changed(db, o, old_status.value if old_status else None,
                          update.status.value, user.id if user else None,
                          user.full_name if user else None)

    if update.status == OrderStatus.COMPLETED and not o.completed_at:
        o.completed_at = datetime.now(timezone.utc)
        if o.started_at:
            started = o.started_at
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            o.actual_duration_min = (o.completed_at - started).total_seconds() / 60

    db.commit()
    db.refresh(o)
    return o


@router.delete("/{order_id}", status_code=204)
def delete_order(order_id: int, request: Request, db: Session = Depends(get_db)):
    user = _user(request, db)
    if not user or user.role != UserRole.DISPATCHER:
        raise HTTPException(403, "Только диспетчер может удалять заказы")
    o = db.query(Order).filter(Order.id == order_id).first()
    if not o:
        raise HTTPException(404, "Заказ не найден")
    if o.status == OrderStatus.IN_PROGRESS:
        raise HTTPException(400, "Нельзя удалить заказ в процессе доставки")
    db.delete(o)
    db.commit()


@router.post("/{order_id}/assign_courier")
def assign_courier(order_id: int, courier_id: int, request: Request, db: Session = Depends(get_db)):
    """Диспетчер назначает курьера на заказ."""
    o = db.query(Order).filter(Order.id == order_id).first()
    if not o:
        raise HTTPException(404, "Заказ не найден")

    courier = db.query(User).filter(
        User.id == courier_id, User.role == UserRole.COURIER, User.is_active == True
    ).first()
    if not courier:
        raise HTTPException(404, "Курьер не найден")

    old_status   = o.status
    o.courier_id = courier_id
    if o.status not in (OrderStatus.COMPLETED, OrderStatus.IN_PROGRESS, OrderStatus.IN_DELIVERY):
        o.status     = OrderStatus.IN_PROGRESS
        o.started_at = o.started_at or datetime.now(timezone.utc)

    dispatcher = _user(request, db)
    on_courier_assigned(db, o, courier_id, courier.full_name,
                        dispatcher.id if dispatcher else None,
                        dispatcher.full_name if dispatcher else None)
    if o.status != old_status:
        on_status_changed(db, o, old_status.value, o.status.value,
                          dispatcher.id if dispatcher else None,
                          dispatcher.full_name if dispatcher else None)
    db.commit()
    db.refresh(o)
    return {"ok": True, "order_id": order_id, "courier_id": courier_id,
            "courier_name": courier.full_name, "order_status": o.status.value}


@router.post("/{order_id}/delay")
def delay_order(order_id: int, reason: str, request: Request, db: Session = Depends(get_db)):
    """Диспетчер помечает заказ как задержанный с указанием причины."""
    user = _user(request, db)
    if not user or user.role != UserRole.DISPATCHER:
        raise HTTPException(403, "Только для диспетчеров")
    o = db.query(Order).filter(Order.id == order_id).first()
    if not o:
        raise HTTPException(404, "Заказ не найден")
    if o.status == OrderStatus.COMPLETED:
        raise HTTPException(400, "Нельзя задержать завершённый заказ")

    old_status = o.status
    o.status = OrderStatus.DELAYED
    if reason:
        prefix = f"[Задержка] {reason}"
        o.dispatcher_notes = prefix + ("\n" + o.dispatcher_notes if o.dispatcher_notes else "")

    on_status_changed(db, o, old_status.value, OrderStatus.DELAYED.value, user.id, user.full_name)
    log_history(db, o.id, "status_changed", old_value=old_status.value,
                new_value="delayed", user_id=user.id, user_name=user.full_name,
                comment=f"Причина: {reason}")
    if o.client_id:
        notify(db, o.client_id, f"Заказ #{o.id} задержан. Причина: {reason}", o.id, "warning")

    db.commit()
    db.refresh(o)
    return {"ok": True, "order_id": order_id, "status": o.status.value}


@router.post("/{order_id}/ping", status_code=200)
def ping_order(order_id: int, request: Request, db: Session = Depends(get_db)):
    """Обновляет last_active_at заказа — подтверждает что курьер активен."""
    o = db.query(Order).filter(Order.id == order_id).first()
    if o and o.status in (OrderStatus.IN_DELIVERY, OrderStatus.IN_PROGRESS):
        o.last_active_at = datetime.now(timezone.utc)
        db.commit()
    return {"ok": True}


@router.post("/{order_id}/confirm")
def confirm_delivery(
    order_id: int,
    rating: int = 5,
    comment: str = None,
    request: Request = None,
    db: Session = Depends(get_db)
):
    """Клиент подтверждает получение и ставит оценку (1-5)."""
    user = _user(request, db)
    o = db.query(Order).filter(Order.id == order_id).first()
    if not o:
        raise HTTPException(404, "Заказ не найден")
    if user and o.client_id != user.id and user.role.value not in ("dispatcher",):
        raise HTTPException(403, "Нет доступа")
    if o.status != OrderStatus.COMPLETED:
        raise HTTPException(400, "Заказ ещё не завершён")
    if not 1 <= rating <= 5:
        raise HTTPException(400, "Оценка должна быть от 1 до 5")

    o.client_confirmed = True
    o.client_rating    = rating
    if comment:
        o.client_comment = comment[:500]

    # Уведомляем курьера об оценке
    if o.courier_id:
        stars = "⭐" * rating
        msg = f"Заказ #{o.id}: клиент оценил доставку {stars} ({rating}/5)"
        if comment:
            msg += f" — «{comment[:60]}»"
        notify(db, o.courier_id, msg, o.id, "success" if rating >= 4 else "info")

    db.commit()
    return {"ok": True, "order_id": order_id, "rating": rating}
