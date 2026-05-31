"""
Модель позиции курьера — хранится в БД для синхронизации между браузерами.
"""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, Float, String, Boolean, DateTime, ForeignKey
from app.database import Base


class CourierPosition(Base):
    __tablename__ = "courier_positions"

    id          = Column(Integer, primary_key=True, index=True)
    courier_id  = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False, index=True)
    order_id    = Column(Integer, ForeignKey("orders.id"), nullable=True)

    lat         = Column(Float, nullable=False)
    lon         = Column(Float, nullable=False)
    speed       = Column(Float, default=0.0)
    heading     = Column(Float, default=0.0)
    mode        = Column(String(20), default="simulation")   # "gps" | "simulation"

    progress    = Column(Float, default=0.0)    # 0..1
    dist_done   = Column(Float, default=0.0)    # км пройдено
    dist_left   = Column(Float, default=0.0)    # км осталось
    eta_sec     = Column(Float, nullable=True)  # секунд до финала

    active      = Column(Boolean, default=True)
    updated_at  = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Имя курьера — сохраняем чтобы не делать JOIN при чтении позиций
    courier_name = Column(String(200), nullable=True)
