"""
Уведомления для пользователей — создаются при смене статуса заказа.
"""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Text
from app.database import Base


class Notification(Base):
    __tablename__ = "notifications"

    id         = Column(Integer, primary_key=True, index=True)
    user_id    = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    order_id   = Column(Integer, ForeignKey("orders.id"), nullable=True)
    message    = Column(Text, nullable=False)
    type       = Column(String(50), default="info")   # "info" | "success" | "warning"
    is_read    = Column(Boolean, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
