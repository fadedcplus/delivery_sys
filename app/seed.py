"""Инициализация склада для демонстрации."""
from app.models.warehouse import Warehouse


def seed_logistics_network(db):
    """Создаёт склад если его ещё нет."""
    if db.query(Warehouse).count() > 0:
        print("OK: Склад уже существует")
        return

    warehouse = Warehouse(
        name      = "Главный склад",
        address   = "Астана, ул. Сейфуллина 1",
        lat       = 51.1801,
        lon       = 71.4460,
        is_active = True,
    )
    db.add(warehouse)
    db.commit()
    print(f"OK: Создан склад '{warehouse.name}'")
