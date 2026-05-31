"""Инженерия признаков для ML-модели."""
import numpy as np
from datetime import datetime

CARGO_TYPE_MAP = {"standard": 0, "fragile": 1, "perishable": 2, "oversized": 3, "hazardous": 4}
WEATHER_MAP    = {"clear": 0, "cloudy": 1, "rain": 2, "snow": 3, "fog": 4}

FEATURE_NAMES = [
    "distance_km", "hour_of_day", "day_of_week", "is_weekend",
    "is_rush_hour", "traffic_level", "weather_code",
    "cargo_weight_kg", "cargo_type_code", "vehicle_speed_kmh",
]


def extract_features(distance_km, departure_time, traffic_level,
                     weather_condition, cargo_weight, cargo_type, vehicle_speed_kmh):
    hour = departure_time.hour
    dow  = departure_time.weekday()
    return np.array([
        distance_km,
        hour,
        dow,
        1 if dow >= 5 else 0,
        1 if (7 <= hour <= 9) or (17 <= hour <= 19) else 0,
        traffic_level,
        WEATHER_MAP.get(weather_condition.lower(), 0),
        cargo_weight,
        CARGO_TYPE_MAP.get(cargo_type.lower(), 0),
        vehicle_speed_kmh,
    ], dtype=float)
