"""Тесты уведомлений."""


def test_notifications_empty_on_start(regular_client):
    resp = regular_client.get("/api/notifications/")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_unread_count(regular_client):
    resp = regular_client.get("/api/notifications/unread_count")
    assert resp.status_code == 200
    assert "count" in resp.json()


def test_notifications_require_auth(client):
    resp = client.get("/api/notifications/")
    assert resp.status_code == 401


def test_mark_all_read(regular_client):
    resp = regular_client.put("/api/notifications/read_all")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
