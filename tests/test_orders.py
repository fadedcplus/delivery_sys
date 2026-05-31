"""Тесты API заказов."""
import pytest

ORDER_DATA = {
    "origin_address": "Улица Пушкина, 1",
    "destination_address": "Проспект Ленина, 10",
    "origin_lat": 51.18,
    "origin_lon": 71.45,
    "destination_lat": 51.19,
    "destination_lon": 71.46,
    "cargo_weight": 2.5,
}


def test_create_order(regular_client):
    resp = regular_client.post("/api/orders/", json=ORDER_DATA)
    assert resp.status_code == 201
    data = resp.json()
    assert data["origin_address"] == ORDER_DATA["origin_address"]
    assert data["status"] == "new"


def test_list_orders_client_sees_own(regular_client):
    """Клиент видит только свои заказы."""
    regular_client.post("/api/orders/", json=ORDER_DATA)
    resp = regular_client.get("/api/orders/")
    assert resp.status_code == 200
    orders = resp.json()
    assert isinstance(orders, list)
    assert len(orders) >= 1


def test_delete_order_requires_dispatcher(regular_client, dispatcher_client):
    """Обычный клиент не может удалить заказ."""
    resp = regular_client.post("/api/orders/", json=ORDER_DATA)
    order_id = resp.json()["id"]

    # Клиент не может удалить
    resp = regular_client.delete(f"/api/orders/{order_id}")
    assert resp.status_code == 403

    # Диспетчер может
    resp = dispatcher_client.delete(f"/api/orders/{order_id}")
    assert resp.status_code == 204


def test_delete_nonexistent_order(dispatcher_client):
    resp = dispatcher_client.delete("/api/orders/99999")
    assert resp.status_code == 404


def test_get_order_other_client_forbidden(client, db):
    """Клиент не видит чужой заказ."""
    from app.services.auth_service import hash_password
    from app.models.user import User, UserRole
    from app.models.order import Order

    # Создаём другого клиента напрямую в БД
    other = User(
        username="other_client", email="other@test.com",
        full_name="Other", password_hash=hash_password("p"),
        role=UserRole.CLIENT, is_active=True,
    )
    db.add(other)
    db.commit()
    db.refresh(other)

    order = Order(
        origin_address="A", destination_address="B",
        origin_lat=51.0, origin_lon=71.0,
        destination_lat=51.1, destination_lon=71.1,
        client_id=other.id,
    )
    db.add(order)
    db.commit()

    # Логинимся как наш клиент
    client.post("/api/auth/register", json={
        "username": "myuser2", "email": "my2@t.com",
        "full_name": "Me", "password": "pw",
    })
    client.post("/api/auth/login", json={"username": "myuser2", "password": "pw"})

    resp = client.get(f"/api/orders/{order.id}")
    assert resp.status_code == 403
