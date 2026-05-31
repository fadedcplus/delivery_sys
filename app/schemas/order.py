"""Pydantic-схемы заказов."""
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict
from app.models.order import OrderStatus, CargoType


class OrderCreate(BaseModel):
    origin_address:        str
    destination_address:   str
    origin_lat:            float
    origin_lon:            float
    destination_lat:       float
    destination_lon:       float
    cargo_description:     Optional[str]      = None
    cargo_weight:          float              = 1.0
    cargo_volume:          float              = 0.1
    cargo_type:            CargoType          = CargoType.STANDARD
    priority:              Optional[str]      = "normal"   # normal|high|vip
    client_comment:        Optional[str]      = None
    is_fragile:            bool               = False
    desired_delivery_time: Optional[datetime] = None
    dispatcher_notes:      Optional[str]      = None


class OrderUpdate(BaseModel):
    status:               Optional[OrderStatus] = None
    courier_id:           Optional[int]         = None
    dispatcher_notes:     Optional[str]         = None
    actual_duration_min:  Optional[float]       = None
    client_confirmed:     Optional[bool]        = None
    client_rating:        Optional[int]         = None
    client_comment:       Optional[str]         = None
    priority:             Optional[str]         = None


class OrderResponse(BaseModel):
    id:                     int
    client_id:              Optional[int]
    courier_id:             Optional[int]
    route_id:               Optional[int]
    sequence_in_route:      Optional[int]
    origin_address:         str
    destination_address:    str
    origin_lat:             float
    origin_lon:             float
    destination_lat:        float
    destination_lon:        float
    cargo_description:      Optional[str]
    cargo_weight:           float
    cargo_volume:           float
    cargo_type:             CargoType
    is_fragile:             bool
    priority:               Optional[str]     # строка: normal|high|vip
    client_confirmed:       Optional[bool]
    client_rating:          Optional[int]
    client_comment:         Optional[str]
    status:                 OrderStatus
    predicted_duration_min: Optional[float]
    actual_duration_min:    Optional[float]
    route_distance_km:      Optional[float]
    eta_minutes:            Optional[float]
    desired_delivery_time:  Optional[datetime]
    created_at:             datetime
    started_at:             Optional[datetime]
    completed_at:           Optional[datetime]
    dispatcher_notes:       Optional[str]

    model_config = ConfigDict(from_attributes=True)
