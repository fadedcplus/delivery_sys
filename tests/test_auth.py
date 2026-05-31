"""Тесты авторизации."""
import pytest


def test_register_and_login(client):
    """Регистрация нового клиента и вход."""
    resp = client.post("/api/auth/register", json={
        "username": "newuser",
        "email": "newuser@example.com",
        "full_name": "New User",
        "password": "secure123",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["username"] == "newuser"
    assert data["role"] == "client"

    resp = client.post("/api/auth/login", json={
        "username": "newuser", "password": "secure123"
    })
    assert resp.status_code == 200
    assert resp.json()["username"] == "newuser"


def test_login_wrong_password(client):
    """Неверный пароль возвращает 401."""
    client.post("/api/auth/register", json={
        "username": "user2", "email": "u2@e.com",
        "full_name": "User2", "password": "correct",
    })
    resp = client.post("/api/auth/login", json={
        "username": "user2", "password": "wrong"
    })
    assert resp.status_code == 401


def test_me_without_auth(client):
    """GET /api/auth/me без авторизации возвращает 401."""
    resp = client.get("/api/auth/me")
    assert resp.status_code == 401


def test_duplicate_username(client):
    """Нельзя зарегистрировать двух пользователей с одним username."""
    client.post("/api/auth/register", json={
        "username": "dupuser", "email": "dup1@e.com",
        "full_name": "Dup", "password": "pass",
    })
    resp = client.post("/api/auth/register", json={
        "username": "dupuser", "email": "dup2@e.com",
        "full_name": "Dup2", "password": "pass",
    })
    assert resp.status_code == 400
