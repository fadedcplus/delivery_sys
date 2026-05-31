"""Генератор синтетических исторических данных для обучения ML.
Данные скрыты от диспетчера — у них нет client_id/courier_id реальных пользователей.
"""
import random
from datetime import datetime, timedelta, timezone
from app.database import SessionLocal
from app.models.order import Order, OrderStatus, CargoType


# Реальные улицы Астаны для правдоподобных адресов
_STREETS = [
    "пр. Республики", "пр. Достык", "пр. Абая", "ул. Бейбитшилик",
    "пр. Мангилик Ел", "ул. Сейфуллина", "пр. Туран", "ул. Кунаева",
    "пр. Богенбай Батыра", "ул. Бараева", "пр. Кабанбай Батыра",
    "ул. Петрова", "пр. Женис", "ул. Иманова", "пр. Победы",
]


def _random_address():
    return f"{random.choice(_STREETS)}, {random.randint(1, 120)}"


def _simulate_time(distance_km, hour, traffic, weather, cargo_type, speed=50.0):
    base = (distance_km / speed) * 60          # чистое время в пути (мин)
    tf = 1 + traffic * 0.8                     # коэффициент пробок
    wf = 1 + {"clear": 0, "cloudy": .05, "rain": .2, "snow": .4, "fog": .15}.get(weather, 0)
    rf = 1.5 if (7 <= hour <= 9) or (17 <= hour <= 19) else 1.0   # час пик
    cf = 1 + {"standard": 0, "fragile": .1, "perishable": .05,
               "oversized": .2, "hazardous": .15}.get(cargo_type, 0)
    stop_time = random.uniform(1, 4)           # 1–4 мин на остановку (вручение посылки)
    total = base * tf * wf * rf * cf + stop_time
    return max(2.0, total + random.gauss(0, total * 0.05))


def seed_historical_data(n_records: int = 150):
    """Создаёт синтетические завершённые заказы для обучения ML.
    Заказы помечаются как ML-данные (нет client_id) и не мешают демо.
    """
    db = SessionLocal()
    try:
        # Не перегенерировать если уже достаточно данных
        if db.query(Order).filter(Order.status == OrderStatus.COMPLETED).count() >= 50:
            return

        print(f"📊 Генерация {n_records} записей для ML...")
        BASE_LAT, BASE_LON = 51.18, 71.45
        SPREAD = 0.08
        cargo_types = list(CargoType)
        weathers    = ["clear", "cloudy", "rain", "snow", "fog"]
        w_weights   = [0.5, 0.25, 0.1, 0.1, 0.05]
        from app.algorithms.distance import haversine

        orders = []
        for _ in range(n_records):
            o_lat = BASE_LAT + random.uniform(-SPREAD, SPREAD)
            o_lon = BASE_LON + random.uniform(-SPREAD, SPREAD)
            d_lat = BASE_LAT + random.uniform(-SPREAD, SPREAD)
            d_lon = BASE_LON + random.uniform(-SPREAD, SPREAD)
            dist    = haversine(o_lat, o_lon, d_lat, d_lon)
            cargo   = random.choice(cargo_types)
            weather = random.choices(weathers, weights=w_weights)[0]
            traffic = random.uniform(0.1, 0.9)
            created = datetime.now(timezone.utc) - timedelta(days=random.randint(1, 365))
            hour    = random.randint(8, 20)
            start   = created.replace(hour=hour, minute=random.randint(0, 59))
            actual  = _simulate_time(dist, hour, traffic, weather, cargo.value)

            orders.append(Order(
                # Без client_id и courier_id — ML-данные скрыты от диспетчера
                client_id             = None,
                courier_id            = None,
                origin_address        = _random_address(),
                destination_address   = _random_address(),
                origin_lat            = o_lat,
                origin_lon            = o_lon,
                destination_lat       = d_lat,
                destination_lon       = d_lon,
                cargo_weight          = round(random.uniform(0.5, 30), 1),
                cargo_volume          = round(random.uniform(0.01, 5), 2),
                cargo_type            = cargo,
                is_fragile            = (cargo == CargoType.FRAGILE),
                status                = OrderStatus.COMPLETED,
                route_distance_km     = dist,
                actual_duration_min   = actual,
                predicted_duration_min= actual * random.uniform(0.85, 1.15),
                weather_condition     = weather,
                traffic_level         = traffic,
                created_at            = created,
                started_at            = start,
                completed_at          = start + timedelta(minutes=actual),
                dispatcher_notes      = "ml_training_data",
            ))

        db.bulk_save_objects(orders)
        db.commit()
        print(f"✅ ML данные созданы: {n_records} записей")
    finally:
        db.close()
