"""История движения курьера — сохраняется каждые ~10 секунд."""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, Float, DateTime, ForeignKey
from app.database import Base


class CourierLocationHistory(Base):
    __tablename__ = "courier_location_history"

    id          = Column(Integer, primary_key=True, index=True)
    courier_id  = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    order_id    = Column(Integer, ForeignKey("orders.id"), nullable=True)
    lat         = Column(Float, nullable=False)
    lon         = Column(Float, nullable=False)
    speed       = Column(Float, default=0.0)
    recorded_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
