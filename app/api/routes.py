"""
API маршрутов.

Pipeline:
  1. ГА оптимизирует порядок точек (TSP) с дорожными расстояниями OSRM.
  2. OSRM строит детальную геометрию маршрута.
  3. ML-модель прогнозирует время каждого сегмента.
  4. Всё сохраняется в БД, заказы привязываются к маршруту.

Поддерживает несколько заказов одного курьера в одном маршруте.
"""
import json
import logging
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.order import Order, OrderStatus
from app.models.route import Route
from app.models.user import User, UserRole
from app.algorithms.genetic import GeneticAlgorithmTSP
from app.algorithms.osrm import get_distance_matrix, get_route
from app.ml.predictor import predictor
from app.config import settings
from app.services.auth_service import get_current_user
from app.services.event_service import on_courier_assigned, on_status_changed

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/routes", tags=["routes"])


class RouteRequest(BaseModel):
    order_ids:         List[int]
    courier_id:        Optional[int] = None
    traffic_level:     float = 0.5
    weather_condition: str   = "clear"
    respect_priorities: bool = True   # учитывать приоритеты в ГА


# ═══════════════════════════════════════════════════════════
# POST /calculate
# ═══════════════════════════════════════════════════════════
@router.post("/calculate")
def calculate_route(request: RouteRequest, req: Request, db: Session = Depends(get_db)):
    """
    Строит оптимальный TSP-маршрут для списка заказов.
    Если передан courier_id — назначает курьера сразу.
    """
    orders = db.query(Order).filter(Order.id.in_(request.order_ids)).all()
    if not orders:
        raise HTTPException(404, "Заказы не найдены")

    # Проверяем курьера если передан
    courier = None
    if request.courier_id:
        courier = db.query(User).filter(
            User.id == request.courier_id,
            User.role == UserRole.COURIER,
            User.is_active == True,
        ).first()
        if not courier:
            raise HTTPException(404, "Курьер не найден")

    # ── 1. Точки маршрута ─────────────────────────────────
    points = []
    labels = []
    depot  = orders[0]
    points.append((depot.origin_lat, depot.origin_lon))
    labels.append(f"Склад: {depot.origin_address[:40]}")
    for o in orders:
        points.append((o.destination_lat, o.destination_lon))
        labels.append(f"#{o.id}: {o.destination_address[:40]}")

    if len(points) < 2:
        raise HTTPException(400, "Недостаточно точек")

    # ── 2. OSRM матрица расстояний ────────────────────────
    road_matrix = None
    road_times  = None
    osrm_ok     = False
    try:
        osrm_data   = get_distance_matrix(points)
        road_matrix = osrm_data["distances"]
        road_times  = osrm_data["durations"]
        osrm_ok     = True
    except Exception as e:
        log.warning("OSRM matrix недоступен (%s), fallback Хаверсин", e)

    # ── 3. Генетический алгоритм ──────────────────────────
    ga = GeneticAlgorithmTSP(
        population_size=settings.GA_POPULATION_SIZE,
        generations    =settings.GA_GENERATIONS,
        mutation_rate  =settings.GA_MUTATION_RATE,
        elite_size     =settings.GA_ELITE_SIZE,
    )
    # Формируем список приоритетов для ГА (depot = normal, остальные из заказов)
    from app.models.order import OrderPriority
    point_priorities = ["normal"]  # depot
    for o in orders:
        p = o.priority or "normal"
        point_priorities.append(p)

    ga_result = ga.run(
        points, labels,
        distance_matrix=road_matrix,
        priorities=point_priorities if request.respect_priorities else None,
    )

    # ── 4. OSRM геометрия маршрута ────────────────────────
    ordered_pts   = ga_result["ordered_points"]
    ordered_labels_raw = ga_result.get("ordered_labels") or labels

    # Гарантируем что depot (склад, points[0]) всегда первый в маршруте
    depot_coord = points[0]
    if ordered_pts and ordered_pts[0] != depot_coord:
        try:
            depot_idx = ordered_pts.index(depot_coord)
            ordered_pts         = ordered_pts[depot_idx:]         + ordered_pts[:depot_idx]
            ordered_labels_raw  = ordered_labels_raw[depot_idx:]  + ordered_labels_raw[:depot_idx]
            # Синхронизируем best_route в ga_result
            br = ga_result["best_route"]
            depot_br_idx = br.index(0)
            ga_result["best_route"] = br[depot_br_idx:] + br[:depot_br_idx]
        except (ValueError, IndexError):
            pass

    road_geometry = None
    real_dist_km  = ga_result["best_distance_km"]
    real_dur_min  = None
    segment_geoms = []

    if osrm_ok:
        try:
            full_route    = get_route(ordered_pts)
            road_geometry = full_route["geometry_coords"]
            real_dist_km  = full_route["distance_km"]
            real_dur_min  = full_route["duration_min"]

            for i in range(len(ordered_pts) - 1):
                try:
                    seg = get_route([ordered_pts[i], ordered_pts[i + 1]])
                    segment_geoms.append(seg["geometry_coords"])
                except Exception:
                    segment_geoms.append([
                        [ordered_pts[i][0],   ordered_pts[i][1]],
                        [ordered_pts[i+1][0], ordered_pts[i+1][1]],
                    ])
        except Exception as e:
            log.warning("OSRM route ошибка (%s)", e)

    if road_geometry is None:
        road_geometry = [[p[0], p[1]] for p in ordered_pts]

    # ── 5. ML прогноз ─────────────────────────────────────
    if osrm_ok and road_matrix:
        route_order = ga_result["best_route"]
        for i, seg in enumerate(ga_result["segments"]):
            fi = route_order[i]
            ti = route_order[(i + 1) % len(route_order)]
            seg["distance_km"] = round(road_matrix[fi][ti], 3)

    cargo_type = orders[0].cargo_type.value if orders[0].cargo_type else "standard"
    ml_result  = predictor.predict_route(
        segments          = ga_result["segments"],
        departure_time    = datetime.now(timezone.utc),
        traffic_level     = request.traffic_level,
        weather_condition = request.weather_condition,
        cargo_weight      = sum(o.cargo_weight or 1.0 for o in orders),
        cargo_type        = cargo_type,
        vehicle_speed_kmh = 50.0,
    )
    for i, seg in enumerate(ga_result["segments"]):
        if i < len(ml_result["segments"]):
            seg["predicted_min"] = ml_result["segments"][i]["predicted_min"]

    # ── 6. Сохраняем маршрут в БД ─────────────────────────
    route_record = Route(
        order_id                 = orders[0].id,
        waypoints_json           = json.dumps(ordered_pts),
        total_distance_km        = real_dist_km,
        ga_generations           = ga_result["generations"],
        ga_best_fitness          = (1.0 / real_dist_km if real_dist_km > 0 else 0),
        predicted_total_min      = ml_result["total_predicted_min"],
        segments_prediction_json = json.dumps(ml_result["segments"]),
        road_geometry_json       = json.dumps(road_geometry),
        segment_geoms_json       = json.dumps(segment_geoms),
        algorithm_version        = "ga_osrm_v2" if osrm_ok else "ga_haversine_v1",
    )
    db.add(route_record)
    db.flush()  # получаем route_record.id

    # ── 7. Обновляем заказы ───────────────────────────────
    seg_times   = [s.get("predicted_min", 0) for s in ml_result["segments"]]
    route_order = ga_result["best_route"]
    try:
        depot_pos = route_order.index(0)
    except ValueError:
        depot_pos = 0

    # Строим карту: point_idx → порядковый номер в маршруте
    sequence_map = {}
    for seq, pt_idx in enumerate(route_order):
        if pt_idx != 0:
            sequence_map[pt_idx] = seq  # 1-based после склада

    dispatcher = get_current_user(req, db)

    for o in orders:
        old_status = o.status
        point_idx  = orders.index(o) + 1

        o.route_id         = route_record.id
        o.sequence_in_route= sequence_map.get(point_idx, point_idx)
        o.route_distance_km= real_dist_km

        # Накопленное время до этой точки (ETA от старта)
        route_pos = None
        try:
            route_pos  = route_order.index(point_idx)
            segs_count = (route_pos - depot_pos) % len(route_order)
            eta        = sum(seg_times[((depot_pos + k) % len(seg_times))]
                             for k in range(segs_count))
        except (ValueError, ZeroDivisionError):
            eta = ml_result["total_predicted_min"]

        o.predicted_duration_min = round(eta, 1)
        o.eta_minutes            = round(eta, 1)

        # Если курьер передан — назначаем
        if courier:
            o.courier_id = courier.id
            if o.status not in (OrderStatus.COMPLETED, OrderStatus.IN_PROGRESS, OrderStatus.IN_DELIVERY):
                o.status     = OrderStatus.IN_PROGRESS
                o.started_at = o.started_at or datetime.now(timezone.utc)
            on_courier_assigned(db, o, courier.id, courier.full_name,
                                dispatcher.id if dispatcher else None,
                                dispatcher.full_name if dispatcher else None)
            if o.status != old_status:
                on_status_changed(db, o, old_status.value, o.status.value,
                                  dispatcher.id if dispatcher else None,
                                  dispatcher.full_name if dispatcher else None)
        else:
            # Без курьера — просто привязываем маршрут
            if o.status == OrderStatus.NEW:
                o.status = OrderStatus.IN_PROGRESS

    db.commit()
    db.refresh(route_record)

    # Формируем список точек в порядке объезда для фронтенда
    ordered_orders = sorted(orders, key=lambda o: o.sequence_in_route or 0)

    return {
        "route_id":             route_record.id,
        "road_matrix":          road_matrix,   # матрица OSRM для жадного алгоритма на фронте
        "courier_assigned":     courier.full_name if courier else None,
        "courier_id":           courier.id if courier else None,
        "ga_result":            ga_result,
        "ml_prediction":        ml_result,
        "road_geometry":        road_geometry,
        "segment_geoms":        segment_geoms,
        "waypoints": [
            {"lat": p[0], "lon": p[1],
             "label": ga_result["ordered_labels"][i] if ga_result.get("ordered_labels") else ""}
            for i, p in enumerate(ordered_pts)
        ],
        "ordered_orders": [
            {
                "id":                  o.id,
                "sequence":            o.sequence_in_route,
                "destination_address": o.destination_address,
                "destination_lat":     o.destination_lat,
                "destination_lon":     o.destination_lon,
                "cargo_weight":        o.cargo_weight,
                "cargo_description":   o.cargo_description,
                "eta_minutes":         o.eta_minutes,
                "status":              o.status.value,
                "priority":            o.priority or "normal",
                "client_comment":      o.client_comment,
                "dispatcher_notes":    o.dispatcher_notes,
            }
            for o in ordered_orders
        ],
        "total_distance_km":    real_dist_km,
        "total_predicted_min":  ml_result["total_predicted_min"],
        "osrm_used":            osrm_ok,
        "osrm_duration_min":    real_dur_min,
        "orders_count":         len(orders),
    }


# ═══════════════════════════════════════════════════════════
# POST /assign_courier — назначить курьера на готовый маршрут
# ═══════════════════════════════════════════════════════════
@router.post("/{route_id}/assign_courier")
def assign_courier_to_route(route_id: int, courier_id: int, req: Request, db: Session = Depends(get_db)):
    """Назначить курьера на все заказы маршрута."""
    user = get_current_user(req, db)
    if not user or user.role != UserRole.DISPATCHER:
        raise HTTPException(403, "Только для диспетчеров")

    courier = db.query(User).filter(
        User.id == courier_id, User.role == UserRole.COURIER, User.is_active == True
    ).first()
    if not courier:
        raise HTTPException(404, "Курьер не найден")

    orders = db.query(Order).filter(Order.route_id == route_id).all()
    if not orders:
        raise HTTPException(404, "Заказов для этого маршрута не найдено")

    for o in orders:
        old_status   = o.status
        o.courier_id = courier_id
        if o.status not in (OrderStatus.COMPLETED, OrderStatus.IN_PROGRESS, OrderStatus.IN_DELIVERY):
            o.status     = OrderStatus.IN_PROGRESS
            o.started_at = o.started_at or datetime.now(timezone.utc)
        on_courier_assigned(db, o, courier_id, courier.full_name,
                            user.id, user.full_name)
        if o.status != old_status:
            on_status_changed(db, o, old_status.value, o.status.value,
                              user.id, user.full_name)
    db.commit()
    return {"ok": True, "route_id": route_id, "courier_id": courier_id,
            "courier_name": courier.full_name, "orders_count": len(orders)}


# ═══════════════════════════════════════════════════════════
# GET /my_route — маршрут текущего курьера (все заказы)
# ═══════════════════════════════════════════════════════════
@router.get("/my_route")
def get_my_route(req: Request, db: Session = Depends(get_db)):
    """Возвращает активный маршрут курьера — все заказы в порядке объезда."""
    user = get_current_user(req, db)
    if not user or user.role != UserRole.COURIER:
        raise HTTPException(403)

    # Ищем заказы этого курьера с route_id
    orders = db.query(Order).filter(
        Order.courier_id == user.id,
        Order.status.in_([OrderStatus.IN_PROGRESS, OrderStatus.IN_DELIVERY]),
        Order.route_id != None,
    ).order_by(Order.sequence_in_route).all()

    if not orders:
        return {"route": None, "orders": []}

    route_id = orders[0].route_id
    route    = db.query(Route).filter(Route.id == route_id).first()

    return {
        "route": {
            "id":                route.id,
            "total_distance_km": route.total_distance_km,
            "predicted_total_min": route.predicted_total_min,
            "road_geometry":     json.loads(route.road_geometry_json) if route.road_geometry_json else None,
            "segment_geoms":     json.loads(route.segment_geoms_json) if route.segment_geoms_json else None,
            "waypoints":         json.loads(route.waypoints_json)     if route.waypoints_json     else [],
        } if route else None,
        "orders": [
            {
                "id":                  o.id,
                "sequence":            o.sequence_in_route,
                "destination_address": o.destination_address,
                "destination_lat":     o.destination_lat,
                "destination_lon":     o.destination_lon,
                "cargo_description":   o.cargo_description,
                "cargo_weight":        o.cargo_weight,
                "cargo_type":          o.cargo_type.value if o.cargo_type else "standard",
                "dispatcher_notes":    o.dispatcher_notes,
                "eta_minutes":         o.eta_minutes,
                "status":              o.status.value,
                "priority":            o.priority or "normal",
                "client_comment":      o.client_comment,
                "dispatcher_notes":    o.dispatcher_notes,
            }
            for o in orders
        ],
        "completed_count": db.query(Order).filter(
            Order.courier_id == user.id,
            Order.route_id   == route_id,
            Order.status     == OrderStatus.COMPLETED,
        ).count(),
        "total_count": db.query(Order).filter(
            Order.courier_id == user.id,
            Order.route_id   == route_id,
        ).count(),
    }


# ═══════════════════════════════════════════════════════════
# GET /detail/{route_id}  и  GET /for_order/{order_id}
# ═══════════════════════════════════════════════════════════
@router.get("/history")
def get_routes_history(days: int = 30, db: Session = Depends(get_db)):
    """История всех маршрутов за период."""
    from datetime import timedelta
    since = datetime.now(timezone.utc) - timedelta(days=days)
    routes = (
        db.query(Route)
        .filter(Route.created_at >= since)
        .order_by(Route.created_at.desc())
        .limit(50)
        .all()
    )
    result = []
    for r in routes:
        orders = db.query(Order).filter(Order.route_id == r.id).all()
        done = sum(1 for o in orders if o.status.value == "completed")
        result.append({
            "id":                r.id,
            "created_at":        r.created_at.isoformat() if r.created_at else None,
            "orders_count":      len(orders),
            "completed_count":   done,
            "total_distance_km": r.total_distance_km,
            "predicted_total_min": r.predicted_total_min,
            "algorithm_version": r.algorithm_version,
        })
    return result


@router.get("/detail/{route_id}")
def get_route_detail(route_id: int, db: Session = Depends(get_db)):
    route = db.query(Route).filter(Route.id == route_id).first()
    if not route:
        raise HTTPException(404, "Маршрут не найден")
    orders = db.query(Order).filter(Order.route_id == route_id).order_by(Order.sequence_in_route).all()
    return {
        "id":                 route.id,
        "total_distance_km":  route.total_distance_km,
        "predicted_total_min":route.predicted_total_min,
        "road_geometry_json": route.road_geometry_json,
        "segment_geoms_json": route.segment_geoms_json,
        "waypoints_json":     route.waypoints_json,
        "algorithm_version":  route.algorithm_version,
        "orders_count":       len(orders),
        "orders": [{"id": o.id, "sequence": o.sequence_in_route,
                    "destination_address": o.destination_address,
                    "status": o.status.value} for o in orders],
    }


@router.get("/for_order/{order_id}")
def get_route_for_order(order_id: int, db: Session = Depends(get_db)):
    order = db.query(Order).filter(Order.id == order_id).first()
    if not order or not order.route_id:
        raise HTTPException(404, "Маршрут не найден")
    return get_route_detail(order.route_id, db)


# ═══════════════════════════════════════════════════════════
# POST /demo_orders — создать демо-заказы для показа
# ═══════════════════════════════════════════════════════════
@router.post("/demo_orders", status_code=201)
def create_demo_orders(req: Request, db: Session = Depends(get_db)):
    """Создать демо-заказы. Если уже есть активные демо-заказы — не создавать повторно."""
    # Проверяем не существуют ли уже демо-заказы
    existing = db.query(Order).filter(
        Order.status.in_([OrderStatus.NEW, OrderStatus.IN_PROGRESS]),
        Order.client_id.is_(None),
    ).count()
    if existing >= 3:
        return {"message": f"Демо-заказы уже существуют ({existing} шт)", "created": 0, "orders": []}

    """Создаёт 5 реалистичных заказов по Астане для демонстрации."""
    from app.models.order import CargoType
    user = get_current_user(req, db)
    if not user or user.role != UserRole.DISPATCHER:
        raise HTTPException(403)

    # Берём первого клиента
    from app.models.user import UserRole as UR
    client = db.query(User).filter(User.role == UR.CLIENT, User.is_active == True).first()
    client_id = client.id if client else None

    WAREHOUSE_LAT, WAREHOUSE_LON = 51.1801, 71.4460
    WAREHOUSE_ADDR = "Астана, ул. Сейфуллина 1 (Главный склад)"

    demo = [
        {"dest_addr": "Астана, пр. Республики 35", "dest_lat": 51.1793, "dest_lon": 71.4456,
         "cargo_desc": "Электроника: ноутбук и аксессуары", "weight": 3.5,
         "cargo_type": CargoType.FRAGILE},
        {"dest_addr": "Астана, ул. Кунаева 12", "dest_lat": 51.1850, "dest_lon": 71.4320,
         "cargo_desc": "Продукты питания, 2 коробки", "weight": 8.0,
         "cargo_type": CargoType.PERISHABLE},
        {"dest_addr": "Астана, пр. Абая 52", "dest_lat": 51.1720, "dest_lon": 71.4250,
         "cargo_desc": "Одежда и обувь", "weight": 2.0,
         "cargo_type": CargoType.STANDARD},
        {"dest_addr": "Астана, ул. Бейбитшилик 18", "dest_lat": 51.1900, "dest_lon": 71.4550,
         "cargo_desc": "Строительные инструменты", "weight": 15.0,
         "cargo_type": CargoType.OVERSIZED},
        {"dest_addr": "Астана, пр. Туран 24", "dest_lat": 51.1650, "dest_lon": 71.4700,
         "cargo_desc": "Медикаменты и витамины", "weight": 1.2,
         "cargo_type": CargoType.FRAGILE},
    ]

    created = []
    for d in demo:
        o = Order(
            client_id           = client_id,
            origin_address      = WAREHOUSE_ADDR,
            origin_lat          = WAREHOUSE_LAT,
            origin_lon          = WAREHOUSE_LON,
            destination_address = d["dest_addr"],
            destination_lat     = d["dest_lat"],
            destination_lon     = d["dest_lon"],
            cargo_description   = d["cargo_desc"],
            cargo_weight        = d["weight"],
            cargo_type          = d["cargo_type"],
            is_fragile          = d["cargo_type"] == CargoType.FRAGILE,
            status              = OrderStatus.NEW,
        )
        db.add(o)
        created.append(o)

    db.commit()
    return {"ok": True, "created": len(created),
            "message": f"Создано {len(created)} демо-заказов по Астане"}


# ═══════════════════════════════════════════════════════════
# POST /greedy_geometry — OSRM-геометрия для жадного маршрута
# ═══════════════════════════════════════════════════════════
class GreedyGeometryRequest(BaseModel):
    points: List[dict]   # [{lat, lon}, ...]


@router.post("/greedy_geometry")
def get_greedy_geometry(request: GreedyGeometryRequest):
    """
    Принимает точки в порядке жадного алгоритма и возвращает
    реальную OSRM-геометрию маршрута по дорогам.
    """
    pts = [(p["lat"], p["lon"]) for p in request.points]
    if len(pts) < 2:
        raise HTTPException(400, "Нужно минимум 2 точки")
    try:
        result = get_route(pts)
        return {
            "geometry": result["geometry_coords"],
            "distance_km": result["distance_km"],
            "duration_min": result["duration_min"],
            "osrm_used": True,
        }
    except Exception as e:
        log.warning("OSRM greedy_geometry ошибка (%s), возвращаем прямые линии", e)
        return {
            "geometry": [[p[0], p[1]] for p in pts],
            "distance_km": None,
            "duration_min": None,
            "osrm_used": False,
        }


# ═══════════════════════════════════════════════════════════
# GET /courier_workload — нагрузка курьеров
# ═══════════════════════════════════════════════════════════
@router.get("/courier_workload")
def get_courier_workload(db: Session = Depends(get_db)):
    """Возвращает количество активных заказов у каждого курьера."""
    from app.models.user import User, UserRole

    couriers = db.query(User).filter(
        User.role == UserRole.COURIER, User.is_active == True
    ).all()

    result = []
    for c in couriers:
        active_count = db.query(Order).filter(
            Order.courier_id == c.id,
            Order.status.in_([OrderStatus.NEW, OrderStatus.IN_PROGRESS, OrderStatus.IN_DELIVERY])
        ).count()
        result.append({
            "id":           c.id,
            "full_name":    c.full_name,
            "active_count": active_count,
            "overloaded":   active_count >= 5,   # > 5 заказов = перегрузка
            "warning":      active_count >= 3,   # > 3 = предупреждение
        })
    result.sort(key=lambda x: x["active_count"])
    return result
