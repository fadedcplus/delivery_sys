"""
История изменений заказа — кто и когда что изменил.
"""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text
from app.database import Base


class OrderHistory(Base):
    __tablename__ = "order_history"

    id         = Column(Integer, primary_key=True, index=True)
    order_id   = Column(Integer, ForeignKey("orders.id"), nullable=False, index=True)
    user_id    = Column(Integer, ForeignKey("users.id"), nullable=True)
    user_name  = Column(String(200), nullable=True)   # кэш имени, чтобы не делать JOIN
    action     = Column(String(100), nullable=False)  # "status_changed", "courier_assigned", etc.
    old_value  = Column(String(500), nullable=True)
    new_value  = Column(String(500), nullable=True)
    comment    = Column(Text, nullable=True)
    changed_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
