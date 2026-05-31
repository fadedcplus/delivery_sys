"""
Фикстуры pytest — тестовая БД в памяти, тестовый клиент FastAPI.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.database import Base, get_db

# SQLite в памяти для тестов — StaticPool гарантирует одно соединение для всех
TEST_DB_URL = "sqlite:///:memory:"

engine_test = create_engine(
    TEST_DB_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine_test)


def override_get_db():
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db


@pytest.fixture(scope="session", autouse=True)
def create_tables():
    """Создаём таблицы один раз для всех тестов."""
    from app.models import order, vehicle, route, user, courier_position  # noqa
    from app.models.notification import Notification  # noqa
    from app.models.order_history import OrderHistory  # noqa
    Base.metadata.create_all(bind=engine_test)
    yield
    Base.metadata.drop_all(bind=engine_test)


@pytest.fixture
def db():
    session = TestingSession()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def client():
    return TestClient(app)


def _ensure_user(db, username, email, full_name, role, password="password123"):
    """Создаёт пользователя если ещё не существует."""
    from app.services.auth_service import hash_password
    from app.models.user import User
    existing = db.query(User).filter(User.username == username).first()
    if not existing:
        user = User(
            username=username, email=email, full_name=full_name,
            password_hash=hash_password(password), role=role, is_active=True,
        )
        db.add(user)
        db.commit()


@pytest.fixture
def dispatcher_client(db):
    """Независимый клиент с авторизованным диспетчером."""
    from app.models.user import UserRole
    _ensure_user(db, "test_dispatcher", "dispatcher@test.com", "Test Dispatcher", UserRole.DISPATCHER)
    c = TestClient(app)
    resp = c.post("/api/auth/login", json={"username": "test_dispatcher", "password": "password123"})
    assert resp.status_code == 200
    return c


@pytest.fixture
def courier_client(db):
    """Независимый клиент с авторизованным курьером."""
    from app.models.user import UserRole
    _ensure_user(db, "test_courier", "courier@test.com", "Test Courier", UserRole.COURIER)
    c = TestClient(app)
    resp = c.post("/api/auth/login", json={"username": "test_courier", "password": "password123"})
    assert resp.status_code == 200
    return c


@pytest.fixture
def regular_client(db):
    """Независимый клиент с авторизованным обычным пользователем (клиент)."""
    from app.models.user import UserRole
    _ensure_user(db, "test_client", "client@test.com", "Test Client", UserRole.CLIENT)
    c = TestClient(app)
    resp = c.post("/api/auth/login", json={"username": "test_client", "password": "password123"})
    assert resp.status_code == 200
    return c
