"""Модель заказа."""
import enum
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Float, DateTime, Enum, Boolean, Text, ForeignKey
from app.database import Base


class OrderStatus(str, enum.Enum):
    NEW         = "new"
    IN_PROGRESS = "in_progress"
    IN_DELIVERY = "in_delivery"
    COMPLETED   = "completed"
    DELAYED     = "delayed"


class CargoType(str, enum.Enum):
    STANDARD   = "standard"
    FRAGILE    = "fragile"
    PERISHABLE = "perishable"
    OVERSIZED  = "oversized"
    HAZARDOUS  = "hazardous"


class OrderPriority(str, enum.Enum):
    NORMAL  = "normal"   # обычный
    HIGH    = "high"     # срочный — ГА ставит ближе к началу
    VIP     = "vip"      # VIP — всегда первый в маршруте


class Order(Base):
    __tablename__ = "orders"

    id                    = Column(Integer, primary_key=True, index=True)
    client_id             = Column(Integer, ForeignKey("users.id"), nullable=True)
    courier_id            = Column(Integer, ForeignKey("users.id"), nullable=True)
    route_id              = Column(Integer, ForeignKey("routes.id"), nullable=True)
    sequence_in_route     = Column(Integer, nullable=True)
    # Адреса
    origin_address        = Column(String(500), nullable=False)
    destination_address   = Column(String(500), nullable=False)
    origin_lat            = Column(Float, nullable=False)
    origin_lon            = Column(Float, nullable=False)
    destination_lat       = Column(Float, nullable=False)
    destination_lon       = Column(Float, nullable=False)
    # Груз
    cargo_description     = Column(String(500), nullable=True)
    cargo_weight          = Column(Float, default=1.0)
    cargo_volume          = Column(Float, default=0.1)
    cargo_type            = Column(Enum(CargoType), default=CargoType.STANDARD)
    is_fragile            = Column(Boolean, default=False)
    # Приоритет и подтверждение
    priority              = Column(String(20), default="normal")  # normal|high|vip
    client_confirmed      = Column(Boolean, default=False)  # клиент подтвердил получение
    client_rating         = Column(Integer, nullable=True)  # оценка 1-5
    client_comment        = Column(String(500), nullable=True)  # комментарий к заказу
    # Время
    desired_delivery_time = Column(DateTime, nullable=True)
    created_at            = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    started_at            = Column(DateTime, nullable=True)
    completed_at          = Column(DateTime, nullable=True)
    last_active_at        = Column(DateTime, nullable=True)  # последняя активность симуляции
    # Прогнозы
    predicted_duration_min= Column(Float, nullable=True)
    actual_duration_min   = Column(Float, nullable=True)
    route_distance_km     = Column(Float, nullable=True)
    eta_minutes           = Column(Float, nullable=True)
    # Статус и заметки
    status                = Column(Enum(OrderStatus), default=OrderStatus.NEW)
    dispatcher_notes      = Column(Text, nullable=True)
    # ML-признаки
    weather_condition     = Column(String(50), default="clear")
    traffic_level         = Column(Float, default=0.5)
