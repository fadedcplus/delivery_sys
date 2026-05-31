"""
Настройка подключения к базе данных.
SQLAlchemy 2.0+ совместимо с Python 3.13.
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from app.config import settings

os.makedirs("data", exist_ok=True)
os.makedirs("models_saved", exist_ok=True)

engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False} if "sqlite" in settings.DATABASE_URL else {}
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# SQLAlchemy 2.0: DeclarativeBase вместо устаревшего declarative_base()
class Base(DeclarativeBase):
    pass


def get_db():
    """Dependency для получения сессии БД в endpoint'ах."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Создаёт все таблицы в базе данных."""
    from app.models import order, route, user, courier_position  # noqa
    from app.models.notification import Notification  # noqa
    from app.models.order_history import OrderHistory  # noqa
    Base.metadata.create_all(bind=engine)
    print("OK: Таблицы базы данных созданы")
