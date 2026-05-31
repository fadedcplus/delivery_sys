"""
Модель пользователя системы.
Три роли: client (клиент), courier (курьер), dispatcher (диспетчер/менеджер).
"""
import enum
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Enum, Boolean, DateTime, Float
from app.database import Base


class UserRole(str, enum.Enum):
    CLIENT     = "client"      # Клиент — создаёт заказы, отслеживает
    COURIER    = "courier"     # Курьер — видит назначенные заказы, маршрут
    DISPATCHER = "dispatcher"  # Диспетчер — полный доступ


class User(Base):
    __tablename__ = "users"

    id           = Column(Integer, primary_key=True, index=True)
    username     = Column(String(80),  unique=True, nullable=False, index=True)
    email        = Column(String(200), unique=True, nullable=False)
    full_name    = Column(String(200), nullable=False)
    password_hash= Column(String(256), nullable=False)
    role         = Column(Enum(UserRole), default=UserRole.CLIENT, nullable=False)
    is_active    = Column(Boolean, default=True)
    phone        = Column(String(30), nullable=True)
    created_at   = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_login   = Column(DateTime, nullable=True)

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"
