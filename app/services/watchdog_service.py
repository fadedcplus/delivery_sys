"""
Watchdog — фоновая задача.

Каждые 5 минут проверяет:
1. Заказы in_progress/in_delivery без активности > 30 мин → помечает как delayed
2. Заказы со статусом delayed > 60 мин → уведомляет диспетчера
"""
import asyncio
import logging
from datetime import datetime, timezone, timedelta

log = logging.getLogger(__name__)


async def watchdog_loop(get_db_fn):
    """Запускается как asyncio task при старте приложения."""
    await asyncio.sleep(60)  # ждём 1 минуту после старта
    while True:
        try:
            await check_stuck_orders(get_db_fn)
        except Exception as e:
            log.error("watchdog error: %s", e)
        await asyncio.sleep(300)  # каждые 5 минут


async def check_stuck_orders(get_db_fn):
    from app.models.order import Order, OrderStatus
    from app.models.user import User, UserRole
    from app.models.courier_position import CourierPosition
    from app.services.event_service import notify, log_history

    db   = next(get_db_fn())
    now  = datetime.now(timezone.utc)
    threshold_stuck  = now - timedelta(minutes=30)
    threshold_delayed = now - timedelta(minutes=60)

    try:
        # 1. Заказы in_progress/in_delivery без активности курьера > 30 мин
        stuck = db.query(Order).filter(
            Order.status.in_([OrderStatus.IN_PROGRESS, OrderStatus.IN_DELIVERY]),
            Order.started_at.isnot(None),
            Order.started_at < threshold_stuck,
        ).all()

        for o in stuck:
            # Проверяем активен ли курьер
            if o.courier_id:
                pos = db.query(CourierPosition).filter(
                    CourierPosition.courier_id == o.courier_id,
                    CourierPosition.active == True,
                ).first()
                # Если курьер активен — всё ок
                if pos and pos.updated_at:
                    last = pos.updated_at.replace(tzinfo=timezone.utc)
                    if (now - last).total_seconds() < 120:
                        continue

            # Помечаем как задержанный
            if o.status != OrderStatus.DELAYED:
                old = o.status
                o.status = OrderStatus.DELAYED
                log_history(db, o.id, "status_changed",
                            old_value=old.value, new_value="delayed",
                            user_name="Система",
                            comment="Автоматически: нет активности курьера > 30 мин")
                if o.client_id:
                    notify(db, o.client_id,
                           f"Заказ #{o.id} задержан — нет активности курьера",
                           o.id, "warning")
                log.warning("Заказ #%d помечен delayed (нет активности)", o.id)

        # 2. Уведомляем диспетчера о долго задержанных
        long_delayed = db.query(Order).filter(
            Order.status == OrderStatus.DELAYED,
            Order.started_at < threshold_delayed,
        ).all()

        if long_delayed:
            dispatchers = db.query(User).filter(
                User.role == UserRole.DISPATCHER, User.is_active == True
            ).all()
            for d in dispatchers:
                notify(db, d.id,
                       f"⚠ {len(long_delayed)} заказов задержаны > 60 мин. Требуется переназначение.",
                       type="warning")

        db.commit()
        if stuck or long_delayed:
            log.info("watchdog: stuck=%d, long_delayed=%d", len(stuck), len(long_delayed))
    finally:
        db.close()
