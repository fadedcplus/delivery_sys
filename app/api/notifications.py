"""
API уведомлений — клиент/курьер/диспетчер получают уведомления о статусах заказов.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.auth_service import get_current_user
from app.models.notification import Notification

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("/")
def get_notifications(request: Request, db: Session = Depends(get_db)):
    """Все уведомления текущего пользователя (непрочитанные первыми)."""
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Требуется авторизация")
    items = (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.is_read.asc(), Notification.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id":         n.id,
            "order_id":   n.order_id,
            "message":    n.message,
            "type":       n.type,
            "is_read":    n.is_read,
            "created_at": n.created_at.isoformat(),
        }
        for n in items
    ]


@router.get("/unread_count")
def unread_count(request: Request, db: Session = Depends(get_db)):
    """Количество непрочитанных уведомлений."""
    user = get_current_user(request, db)
    if not user:
        return {"count": 0}
    count = (
        db.query(Notification)
        .filter(Notification.user_id == user.id, Notification.is_read == False)
        .count()
    )
    return {"count": count}


@router.put("/{notification_id}/read")
def mark_read(notification_id: int, request: Request, db: Session = Depends(get_db)):
    """Отметить уведомление как прочитанное."""
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Требуется авторизация")
    n = db.query(Notification).filter(
        Notification.id == notification_id,
        Notification.user_id == user.id,
    ).first()
    if not n:
        raise HTTPException(404, "Уведомление не найдено")
    n.is_read = True
    db.commit()
    return {"ok": True}


@router.put("/read_all")
def mark_all_read(request: Request, db: Session = Depends(get_db)):
    """Отметить все уведомления как прочитанные."""
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Требуется авторизация")
    db.query(Notification).filter(
        Notification.user_id == user.id,
        Notification.is_read == False,
    ).update({"is_read": True})
    db.commit()
    return {"ok": True}


@router.post("/broadcast")
async def broadcast_notification(
    message: str,
    role: str = "all",    # all | courier | client
    request: Request = None,
    db: Session = Depends(get_db)
):
    """Диспетчер отправляет уведомление всем пользователям выбранной роли."""
    from app.services.auth_service import get_current_user
    from app.models.user import User, UserRole
    from app.models.notification import Notification

    user = get_current_user(request, db)
    if not user or user.role.value != "dispatcher":
        raise HTTPException(403, "Только для диспетчеров")

    q = db.query(User).filter(User.is_active == True)
    if role == "courier":
        q = q.filter(User.role == UserRole.COURIER)
    elif role == "client":
        q = q.filter(User.role == UserRole.CLIENT)
    else:
        q = q.filter(User.role.in_([UserRole.COURIER, UserRole.CLIENT]))

    users = q.all()
    for u in users:
        db.add(Notification(user_id=u.id, message=message, type="info"))
    db.commit()
    return {"ok": True, "sent_to": len(users)}
