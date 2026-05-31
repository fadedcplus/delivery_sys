"""
Сервис событий — создаёт уведомления и записи истории при изменении заказа.
"""
from sqlalchemy.orm import Session
from app.models.notification import Notification
from app.models.order_history import OrderHistory
from app.models.order import Order


_STATUS_LABELS = {
    "new":         "Новый",
    "in_progress": "Курьер назначен",
    "in_delivery": "Курьер везёт",
    "completed":   "Доставлен",
    "delayed":     "Задержан",
}


def notify(db: Session, user_id: int, message: str, order_id: int = None, type: str = "info"):
    """Создать уведомление для пользователя."""
    db.add(Notification(user_id=user_id, order_id=order_id, message=message, type=type))


def log_history(db: Session, order_id: int, action: str,
                old_value: str = None, new_value: str = None,
                user_id: int = None, user_name: str = None, comment: str = None):
    """Записать событие в историю заказа."""
    db.add(OrderHistory(
        order_id=order_id, user_id=user_id, user_name=user_name,
        action=action, old_value=old_value, new_value=new_value, comment=comment,
    ))


def on_status_changed(db: Session, order: Order, old_status: str, new_status: str,
                      changed_by_id: int = None, changed_by_name: str = None):
    """Вызывается при смене статуса заказа — создаёт уведомления, историю и WS broadcast."""
    # Асинхронный broadcast — запускаем в фоне
    try:
        import asyncio
        from app.api.tracking import broadcast_order_update
        loop = asyncio.get_running_loop()
        loop.create_task(broadcast_order_update(order.id, new_status, order.client_id))
    except RuntimeError:
        pass  # не в async контексте — пропускаем broadcast
    except Exception:
        pass
    old_label = _STATUS_LABELS.get(old_status, old_status)
    new_label = _STATUS_LABELS.get(new_status, new_status)

    log_history(db, order.id, "status_changed",
                old_value=old_status, new_value=new_status,
                user_id=changed_by_id, user_name=changed_by_name)

    msg_client = f"Заказ #{order.id}: статус изменён — {old_label} → {new_label}"
    ntype = "success" if new_status == "completed" else "warning" if new_status == "delayed" else "info"

    # Уведомляем клиента
    if order.client_id:
        notify(db, order.client_id, msg_client, order.id, ntype)

    # Уведомляем курьера
    if order.courier_id and order.courier_id != changed_by_id:
        notify(db, order.courier_id, msg_client, order.id, ntype)


def on_courier_assigned(db: Session, order: Order, courier_id: int, courier_name: str,
                        dispatcher_id: int = None, dispatcher_name: str = None):
    """Вызывается при назначении курьера на заказ."""
    log_history(db, order.id, "courier_assigned",
                new_value=str(courier_id),
                user_id=dispatcher_id, user_name=dispatcher_name,
                comment=f"Назначен курьер: {courier_name}")

    # Уведомляем клиента
    if order.client_id:
        notify(db, order.client_id,
               f"Заказ #{order.id}: назначен курьер {courier_name}",
               order.id, "info")

    # Уведомляем курьера
    notify(db, courier_id,
           f"Вам назначен заказ #{order.id}: {order.destination_address[:60]}",
           order.id, "info")
