"""Центральный склад."""
import enum
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime
from app.database import Base


class Warehouse(Base):
    __tablename__ = "warehouses"

    id         = Column(Integer, primary_key=True, index=True)
    name       = Column(String(200), nullable=False)
    address    = Column(String(500), nullable=False)
    lat        = Column(Float, nullable=False)
    lon        = Column(Float, nullable=False)
    is_active  = Column(Boolean, default=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
