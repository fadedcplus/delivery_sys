"""Маршрут — результат работы ГА + OSRM + ML."""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, Float, DateTime, Text, ForeignKey, String
from app.database import Base


class Route(Base):
    __tablename__ = "routes"

    id                       = Column(Integer, primary_key=True, index=True)
    order_id                 = Column(Integer, ForeignKey("orders.id"), nullable=False)

    # Результат ГА
    waypoints_json           = Column(Text, nullable=False)
    total_distance_km        = Column(Float, nullable=False)
    ga_generations           = Column(Integer)
    ga_best_fitness          = Column(Float)

    # Прогноз ML
    predicted_total_min      = Column(Float, nullable=True)
    segments_prediction_json = Column(Text, nullable=True)

    # Геометрия дорог от OSRM
    road_geometry_json       = Column(Text, nullable=True)
    segment_geoms_json       = Column(Text, nullable=True)

    algorithm_version        = Column(String(30), default="ga_osrm_v2")
    created_at               = Column(DateTime, default=lambda: datetime.now(timezone.utc))
