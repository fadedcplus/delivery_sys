"""
Генерация 100 исторических заказов для аналитики.
Запуск: python generate_history.py

Создаёт реалистичные завершённые заказы за последние 30 дней:
- Разные адреса по Астане
- Реальные времена с учётом часа пик, погоды, трафика
- Распределение по курьерам и типам груза
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

import random
from datetime import datetime, timezone, timedelta
from app.database import SessionLocal
from app.models.order import Order, OrderStatus, CargoType
from app.models.user import User, UserRole
from app.models.warehouse import Warehouse

# Реальные адреса Астаны с координатами
ASTANA_ADDRESSES = [
    ("Астана, пр. Абая 52",            51.1694, 71.4491),
    ("Астана, ул. Кунаева 12",          51.1612, 71.4705),
    ("Астана, пр. Туран 24",            51.1553, 71.4321),
    ("Астана, ул. Бейбитшилик 18",      51.1733, 71.4123),
    ("Астана, пр. Республики 35",       51.1890, 71.4720),
    ("Астана, ул. Сейфуллина 14",       51.1450, 71.4550),
    ("Астана, ул. Иманова 19",          51.1980, 71.4200),
    ("Астана, мкр. Юго-Восток, 14",     51.1630, 71.4900),
    ("Астана, пр. Победы 11",           51.2050, 71.4640),
    ("Астана, ул. Момышулы 2/1",        51.1500, 71.4750),
    ("Астана, ул. Кабанбай Батыра 3",   51.1780, 71.4020),
    ("Астана, мкр. Алматы 15",          51.2100, 71.4380),
    ("Астана, ул. Желтоксан 26",        51.1560, 71.4610),
    ("Астана, пр. Назарбаева 44",       51.1820, 71.4560),
    ("Астана, ул. Бараева 8",           51.1700, 71.4330),
    ("Астана, мкр. Самал 4",            51.1640, 71.4820),
    ("Астана, ул. Акмешит 9",           51.1910, 71.4150),
    ("Астана, пр. Богенбай батыра 27",  51.1760, 71.4670),
    ("Астана, ул. Тауелсиздик 34",      51.1680, 71.4240),
    ("Астана, мкр. Коктем 12",          51.2000, 71.4900),
    ("Астана, ул. Аль-Фараби 8",        51.1920, 71.4480),
    ("Астана, ул. Достык 5",            51.1590, 71.4160),
    ("Астана, пр. Сарыарка 22",         51.1840, 71.4350),
    ("Астана, ул. Петрова 18",          51.1710, 71.4780),
    ("Астана, ул. Валиханова 7",        51.1650, 71.4420),
]

CARGO_TYPES = [
    (CargoType.STANDARD,   "Продукты питания",         1.5, 0.5),
    (CargoType.STANDARD,   "Одежда и обувь",            2.0, 0.3),
    (CargoType.FRAGILE,    "Электроника",               1.0, 0.15),
    (CargoType.PERISHABLE, "Медикаменты и витамины",    0.5, 0.1),
    (CargoType.STANDARD,   "Строительные инструменты",  5.0, 0.1),
    (CargoType.FRAGILE,    "Посуда и декор",            3.0, 0.1),
    (CargoType.OVERSIZED,  "Мебель (малые детали)",     8.0, 0.05),
    (CargoType.STANDARD,   "Книги и канцтовары",        2.5, 0.1),
    (CargoType.STANDARD,   "Спортивный инвентарь",      4.0, 0.1),
    (CargoType.PERISHABLE, "Цветы",                     1.0, 0.05),
]

WEATHER = ["clear", "clear", "clear", "cloudy", "cloudy", "rain", "snow"]
PRIORITIES = ["normal", "normal", "normal", "normal", "high", "vip"]
COMMENTS = [
    "Позвоните за 10 минут",
    "Код домофона 1234",
    "Оставьте у двери",
    "Только до 18:00",
    None, None, None, None,
]


def simulate_duration(dist_km, hour, weather, traffic, cargo_weight):
    """Реалистичная формула времени доставки."""
    base = dist_km / 40 * 60  # базовое время в минутах при 40км/ч

    # Час пик
    if 7 <= hour <= 9 or 17 <= hour <= 19:
        base *= 1.4
    # Погода
    if weather == "snow":
        base *= 1.5
    elif weather == "rain":
        base *= 1.2
    # Трафик
    base *= (1 + traffic * 0.5)
    # Вес
    base *= (1 + cargo_weight * 0.02)
    # Случайность ±15%
    base *= random.uniform(0.85, 1.15)
    return round(base, 1)


def haversine(lat1, lon1, lat2, lon2):
    from math import radians, sin, cos, sqrt, atan2
    R = 6371
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat/2)**2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2)**2
    return R * 2 * atan2(sqrt(a), sqrt(1 - a))


def main():
    db = SessionLocal()
    try:
        # Получаем пользователей
        clients   = db.query(User).filter(User.role == UserRole.CLIENT).all()
        couriers  = db.query(User).filter(User.role == UserRole.COURIER).all()
        warehouse = db.query(Warehouse).first()

        if not clients or not couriers or not warehouse:
            print("❌ Нет клиентов/курьеров/склада. Запустите сначала: python run.py")
            return

        print(f"Клиентов: {len(clients)}, Курьеров: {len(couriers)}")

        created = 0
        now = datetime.now(timezone.utc)

        for i in range(100):
            # Случайная дата за последние 30 дней
            days_ago = random.randint(0, 30)
            hour     = random.choice([8,9,10,11,12,13,14,15,16,17,18,19,20])
            created_at = now - timedelta(days=days_ago, hours=random.randint(0,2),
                                         minutes=random.randint(0,59))
            created_at = created_at.replace(hour=hour, minute=random.randint(0,59))

            # Адрес доставки
            addr, dlat, dlon = random.choice(ASTANA_ADDRESSES)

            # Груз
            cargo_type, cargo_desc, cargo_weight, _ = random.choice(CARGO_TYPES)

            # Условия
            weather  = random.choice(WEATHER)
            traffic  = round(random.uniform(0.1, 0.9), 2)
            priority = random.choice(PRIORITIES)

            # Расстояние и время
            dist_km  = round(haversine(warehouse.lat, warehouse.lon, dlat, dlon), 2)
            pred_min = simulate_duration(dist_km, hour, weather, traffic, cargo_weight)
            # Фактическое время ±20% от прогноза
            actual_min = round(pred_min * random.uniform(0.8, 1.3), 1)

            started_at   = created_at + timedelta(minutes=random.randint(5, 30))
            completed_at = started_at + timedelta(minutes=actual_min)

            order = Order(
                client_id             = random.choice(clients).id,
                courier_id            = random.choice(couriers).id,
                origin_address        = warehouse.address,
                origin_lat            = warehouse.lat,
                origin_lon            = warehouse.lon,
                destination_address   = addr,
                destination_lat       = dlat,
                destination_lon       = dlon,
                cargo_description     = cargo_desc,
                cargo_weight          = cargo_weight,
                cargo_type            = cargo_type,
                priority              = priority,
                client_comment        = random.choice(COMMENTS),
                status                = OrderStatus.COMPLETED,
                weather_condition     = weather,
                traffic_level         = traffic,
                route_distance_km     = dist_km,
                predicted_duration_min= round(pred_min, 1),
                actual_duration_min   = actual_min,
                client_confirmed      = random.choice([True, True, True, False]),
                client_rating         = random.choice([4, 4, 5, 5, 5, 3, None]),
                created_at            = created_at,
                started_at            = started_at,
                completed_at          = completed_at,
            )
            db.add(order)
            created += 1

            if created % 20 == 0:
                db.commit()
                print(f"  Создано {created}/100...")

        db.commit()
        print(f"\n✅ Готово! Создано {created} заказов")
        print("Теперь откройте Аналитику — графики и статистика заполнены")

    finally:
        db.close()


if __name__ == "__main__":
    main()
