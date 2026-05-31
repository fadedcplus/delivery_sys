"""API аналитики."""
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.database import get_db
from app.models.order import Order, OrderStatus
from app.models.order_history import OrderHistory
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/summary")
def get_summary(days: int = Query(30), db: Session = Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    total     = db.query(Order).filter(Order.created_at >= since).count()
    completed = db.query(Order).filter(Order.status == OrderStatus.COMPLETED,
                                       Order.created_at >= since).count()
    avg_actual = db.query(func.avg(Order.actual_duration_min)).filter(
        Order.actual_duration_min.isnot(None), Order.created_at >= since).scalar() or 0
    avg_pred   = db.query(func.avg(Order.predicted_duration_min)).filter(
        Order.predicted_duration_min.isnot(None), Order.created_at >= since).scalar() or 0
    delayed_15 = db.query(Order).filter(
        Order.actual_duration_min.isnot(None),
        Order.predicted_duration_min.isnot(None),
        Order.actual_duration_min > Order.predicted_duration_min + 15,
        Order.created_at >= since).count()
    return {
        "period_days": days, "total_orders": total, "completed_orders": completed,
        "avg_actual_min": round(avg_actual, 1), "avg_predicted_min": round(avg_pred, 1),
        "delay_percentage": round(delayed_15 / completed * 100, 1) if completed else 0,
    }


@router.get("/deliveries_by_day")
def deliveries_by_day(days: int = Query(30), db: Session = Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    # Группировка на стороне БД — не грузим все заказы в память
    date_col = func.strftime("%Y-%m-%d", Order.created_at)
    rows = (
        db.query(date_col, func.count(Order.id))
        .filter(Order.created_at >= since)
        .group_by(date_col)
        .order_by(date_col)
        .all()
    )
    return {"labels": [r[0] for r in rows], "values": [r[1] for r in rows]}


@router.get("/status_distribution")
def status_distribution(db: Session = Depends(get_db)):
    result = db.query(Order.status, func.count(Order.id)).group_by(Order.status).all()
    return {status.value: count for status, count in result}


@router.get("/order_history/{order_id}")
def get_order_history(order_id: int, request: Request, db: Session = Depends(get_db)):
    """История изменений конкретного заказа."""
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Требуется авторизация")
    rows = (
        db.query(OrderHistory)
        .filter(OrderHistory.order_id == order_id)
        .order_by(OrderHistory.changed_at.asc())
        .all()
    )
    return [
        {
            "id":         r.id,
            "action":     r.action,
            "old_value":  r.old_value,
            "new_value":  r.new_value,
            "user_name":  r.user_name,
            "comment":    r.comment,
            "changed_at": r.changed_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/couriers_stats")
def couriers_stats(days: int = Query(30), db: Session = Depends(get_db)):
    """Статистика работы каждого курьера за период."""
    from app.models.user import User, UserRole
    since = datetime.now(timezone.utc) - timedelta(days=days)

    couriers = db.query(User).filter(
        User.role == UserRole.COURIER, User.is_active == True
    ).all()

    result = []
    for c in couriers:
        orders = db.query(Order).filter(
            Order.courier_id == c.id,
            Order.client_id  != None,
            Order.created_at >= since,
        ).all()

        completed = [o for o in orders if o.status == OrderStatus.COMPLETED]
        active    = [o for o in orders if o.status in ('new','in_progress','in_delivery')]

        times = [o.actual_duration_min for o in completed if o.actual_duration_min]
        dists = [o.route_distance_km   for o in completed if o.route_distance_km]

        avg_time = round(sum(times) / len(times), 1) if times else None
        avg_dist = round(sum(dists) / len(dists), 2) if dists else None
        total_km = round(sum(dists), 1) if dists else 0

        # Точность ML: насколько прогноз совпал с фактом
        ml_pairs = [(o.predicted_duration_min, o.actual_duration_min)
                    for o in completed
                    if o.predicted_duration_min and o.actual_duration_min]
        ml_accuracy = None
        if ml_pairs:
            errors = [abs(p - a) / a * 100 for p, a in ml_pairs]
            ml_accuracy = round(100 - sum(errors) / len(errors), 1)

        result.append({
            "id":           c.id,
            "full_name":    c.full_name,
            "username":     c.username,
            "total_orders": len(orders),
            "completed":    len(completed),
            "active":       len(active),
            "avg_time_min": avg_time,
            "avg_dist_km":  avg_dist,
            "total_km":     total_km,
            "ml_accuracy":  ml_accuracy,
        })

    result.sort(key=lambda x: x["completed"], reverse=True)
    return result


@router.get("/dispatcher_log")
def dispatcher_log(days: int = Query(7), db: Session = Depends(get_db)):
    """Лог действий диспетчеров за последние N дней."""
    from app.models.user import User, UserRole
    since = datetime.now(timezone.utc) - timedelta(days=days)

    rows = (
        db.query(OrderHistory)
        .filter(OrderHistory.changed_at >= since)
        .order_by(OrderHistory.changed_at.desc())
        .limit(100)
        .all()
    )

    ACTION_RU = {
        "status_changed":   "Статус изменён",
        "courier_assigned": "Курьер назначен",
        "courier_accepted": "Курьер принял",
        "courier_rejected": "Курьер отказался",
    }
    STATUS_RU = {
        "new": "Новый", "in_progress": "В работе",
        "in_delivery": "Курьер едет", "completed": "Доставлен",
        "delayed": "Задержан",
    }

    return [
        {
            "id":         r.id,
            "order_id":   r.order_id,
            "action":     ACTION_RU.get(r.action, r.action),
            "detail":     (STATUS_RU.get(r.old_value,"") + " → " + STATUS_RU.get(r.new_value,""))
                          if r.action == "status_changed" else (r.comment or ""),
            "user_name":  r.user_name or "—",
            "changed_at": r.changed_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/export/orders")
def export_orders_excel(
    days: int = Query(30),
    request: Request = None,
    db: Session = Depends(get_db)
):
    """Экспорт заказов в Excel-формат (CSV с BOM для корректного открытия в Excel)."""
    from fastapi.responses import StreamingResponse
    import io
    import csv

    since  = datetime.now(timezone.utc) - timedelta(days=days)
    orders = db.query(Order).filter(Order.created_at >= since).order_by(Order.created_at.desc()).all()

    STATUS_RU = {
        "new": "Новый", "in_progress": "В работе",
        "in_delivery": "Курьер едет", "completed": "Доставлен", "delayed": "Задержан",
    }

    output = io.StringIO()
    output.write('\ufeff')  # BOM для Excel
    writer = csv.writer(output, delimiter=';')
    writer.writerow([
        "ID", "Статус", "Откуда", "Куда", "Описание груза",
        "Вес (кг)", "Прогноз (мин)", "Факт (мин)", "Расстояние (км)",
        "Создан", "Завершён"
    ])
    for o in orders:
        writer.writerow([
            o.id,
            STATUS_RU.get(o.status.value, o.status.value),
            o.origin_address,
            o.destination_address,
            o.cargo_description or "",
            o.cargo_weight or "",
            o.predicted_duration_min or "",
            o.actual_duration_min or "",
            o.route_distance_km or "",
            o.created_at.strftime("%d.%m.%Y %H:%M") if o.created_at else "",
            o.completed_at.strftime("%d.%m.%Y %H:%M") if o.completed_at else "",
        ])

    output.seek(0)
    filename = f"delivery_report_{datetime.now().strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


@router.get("/couriers_rating")
def couriers_rating(days: int = Query(30), db: Session = Depends(get_db)):
    """Рейтинг курьеров: +1 за доставку в срок, -1 за задержку."""
    from app.models.user import User, UserRole
    since = datetime.now(timezone.utc) - timedelta(days=days)

    couriers = db.query(User).filter(
        User.role == UserRole.COURIER, User.is_active == True
    ).all()

    result = []
    for c in couriers:
        completed = db.query(Order).filter(
            Order.courier_id  == c.id,
            Order.status      == OrderStatus.COMPLETED,
            Order.completed_at >= since,
        ).all()

        on_time  = sum(1 for o in completed
                       if o.actual_duration_min and o.predicted_duration_min
                       and o.actual_duration_min <= o.predicted_duration_min * 1.2)
        late     = len(completed) - on_time
        score    = on_time - late
        total    = len(completed)

        result.append({
            "id":        c.id,
            "full_name": c.full_name,
            "score":     score,
            "on_time":   on_time,
            "late":      late,
            "total":     total,
            "pct":       round(on_time / total * 100, 1) if total else 0,
        })

    result.sort(key=lambda x: x["score"], reverse=True)
    return result


@router.get("/routes_archive")
def routes_archive(days: int = Query(30), db: Session = Depends(get_db)):
    """Архив всех построенных маршрутов за период."""
    from app.models.route import Route
    since = datetime.now(timezone.utc) - timedelta(days=days)
    routes = db.query(Route).filter(Route.created_at >= since).order_by(Route.created_at.desc()).limit(50).all()

    result = []
    for r in routes:
        orders = db.query(Order).filter(Order.route_id == r.id).all()
        done   = sum(1 for o in orders if o.status.value == "completed")
        result.append({
            "id":                 r.id,
            "created_at":         r.created_at.isoformat() if r.created_at else None,
            "orders_count":       len(orders),
            "completed_count":    done,
            "total_distance_km":  r.total_distance_km,
            "predicted_min":      r.predicted_total_min,
            "algorithm_version":  r.algorithm_version,
        })
    return result


@router.get("/courier_path/{courier_id}")
def courier_path(courier_id: int, order_id: int = None, db: Session = Depends(get_db)):
    """История движения курьера для визуализации на карте."""
    try:
        from app.models.courier_location_history import CourierLocationHistory
        q = db.query(CourierLocationHistory).filter(
            CourierLocationHistory.courier_id == courier_id
        )
        if order_id:
            q = q.filter(CourierLocationHistory.order_id == order_id)
        rows = q.order_by(CourierLocationHistory.recorded_at.asc()).limit(500).all()
        return [{"lat": r.lat, "lon": r.lon, "speed": r.speed,
                 "ts": r.recorded_at.isoformat()} for r in rows]
    except Exception:
        return []


@router.get("/courier_workload")
def courier_workload(db: Session = Depends(get_db)):
    """Текущая нагрузка каждого курьера — сколько активных заказов."""
    from app.models.user import User, UserRole
    couriers = db.query(User).filter(
        User.role == UserRole.COURIER, User.is_active == True
    ).all()

    result = []
    for c in couriers:
        active = db.query(Order).filter(
            Order.courier_id == c.id,
            Order.status.in_([OrderStatus.IN_PROGRESS, OrderStatus.IN_DELIVERY]),
        ).count()
        result.append({
            "id": c.id, "full_name": c.full_name,
            "active_orders": active,
            "overloaded": active >= 5,
        })
    return result


@router.get("/ga_benchmark")
def ga_benchmark(db: Session = Depends(get_db)):
    """
    Бенчмарк генетического алгоритма vs жадный алгоритм.
    Запускает TSP на наборах 3/5/8/10/15 точек Астаны.
    Возвращает таблицу: кол-во точек, дистанция ГА, дистанция жадного, улучшение%, время.
    """
    import time, math, random
    from app.algorithms.genetic import GeneticAlgorithmTSP
    from app.algorithms.distance import haversine

    # Тестовые точки — реальные координаты в Астане
    ALL_POINTS = [
        (51.1801, 71.4460),  # Склад
        (51.1694, 71.4491),  # пр. Абая
        (51.1612, 71.4705),  # ул. Кунаева
        (51.1553, 71.4321),  # пр. Туран
        (51.1733, 71.4123),  # ул. Бейбитшилик
        (51.1890, 71.4720),  # пр. Республики
        (51.1450, 71.4550),  # ул. Сейфуллина
        (51.1980, 71.4200),  # ул. Иманова
        (51.1630, 71.4900),  # мкр. Юго-Восток
        (51.2050, 71.4640),  # пр. Победы
        (51.1500, 71.4750),  # ул. Момышулы
        (51.1780, 71.4020),  # ул. Кабанбай Батыра
        (51.2100, 71.4380),  # мкр. Алматы
        (51.1420, 71.4180),  # Тельман
        (51.2000, 71.4900),  # Коктем
    ]

    def haversine_matrix(pts):
        n = len(pts)
        return [[haversine(pts[i][0], pts[i][1], pts[j][0], pts[j][1])
                 if i != j else 0.0 for j in range(n)] for i in range(n)]

    def greedy_tsp(dm):
        """Жадный алгоритм: всегда идём в ближайшую непосещённую точку."""
        n = len(dm)
        visited = [False] * n
        route = [0]
        visited[0] = True
        total = 0.0
        for _ in range(n - 1):
            cur = route[-1]
            best_d, best_j = float("inf"), -1
            for j in range(n):
                if not visited[j] and dm[cur][j] < best_d:
                    best_d, best_j = dm[cur][j], j
            route.append(best_j)
            visited[best_j] = True
            total += best_d
        return total

    results = []
    for n_pts in [3, 5, 8, 10, 15]:
        pts = ALL_POINTS[:n_pts]
        dm  = haversine_matrix(pts)

        # Жадный
        greedy_dist = round(greedy_tsp(dm), 2)

        # ГА
        ga = GeneticAlgorithmTSP(
            population_size=50,
            generations=100,
            mutation_rate=0.02,
            elite_size=10,
        )
        t0 = time.time()
        ga_res = ga.run(pts, distance_matrix=dm)
        elapsed = round(time.time() - t0, 3)

        ga_dist   = ga_res["best_distance_km"]
        impr      = round((greedy_dist - ga_dist) / greedy_dist * 100, 1) if greedy_dist > 0 else 0

        results.append({
            "n_points":    n_pts,
            "ga_dist_km":  ga_dist,
            "greedy_dist_km": greedy_dist,
            "improvement_pct": impr,
            "time_sec":    elapsed,
            "generations": 100,
        })

    return {"results": results}
