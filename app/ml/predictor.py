"""Предсказание времени доставки обученной моделью."""
import os
import json
import joblib
import numpy as np
from datetime import datetime, timedelta
from typing import List, Dict, Any

from app.config import settings
from app.ml.features import extract_features, FEATURE_NAMES


class DeliveryTimePredictor:

    def __init__(self):
        self.model  = None
        self.scaler = None
        self.meta   = {}
        self._load()

    def _load(self):
        mp = settings.ML_MODEL_PATH
        mf = os.path.join(mp, "model.pkl")
        sf = os.path.join(mp, "scaler.pkl")
        mj = os.path.join(mp, "meta.json")
        if os.path.exists(mf):
            self.model  = joblib.load(mf)
        if os.path.exists(sf):
            self.scaler = joblib.load(sf)
        if os.path.exists(mj):
            with open(mj, encoding="utf-8") as f:
                self.meta = json.load(f)

    def reload(self):
        self._load()

    def is_ready(self):
        return self.model is not None

    def predict_segment(self, distance_km, departure_time, traffic_level=0.5,
                        weather_condition="clear", cargo_weight=1.0,
                        cargo_type="standard", vehicle_speed_kmh=50.0) -> float:
        if not self.is_ready():
            return (distance_km / vehicle_speed_kmh) * 60 * (1 + traffic_level * 0.5)
        feats = extract_features(distance_km, departure_time, traffic_level,
                                  weather_condition, cargo_weight, cargo_type,
                                  vehicle_speed_kmh).reshape(1, -1)
        if self.meta.get("model_name") == "LinearRegression" and self.scaler:
            feats = self.scaler.transform(feats)
        return max(1.0, float(self.model.predict(feats)[0]))

    def predict_route(self, segments, departure_time, traffic_level=0.5,
                      weather_condition="clear", cargo_weight=1.0,
                      cargo_type="standard", vehicle_speed_kmh=50.0) -> Dict[str, Any]:
        preds = []
        total = 0.0
        cur_time = departure_time
        for seg in segments:
            dist = seg.get("distance_km", 0.0)
            t = self.predict_segment(dist, cur_time, traffic_level, weather_condition,
                                     cargo_weight, cargo_type, vehicle_speed_kmh)
            preds.append({"from_label": seg.get("from_label",""), "distance_km": round(dist,3),
                          "predicted_min": round(t, 1)})
            total += t
            cur_time = cur_time + timedelta(minutes=t)
        return {"total_predicted_min": round(total, 1),
                "total_predicted_hours": round(total/60, 2),
                "segments": preds,
                "model_name": self.meta.get("model_name", "fallback")}


predictor = DeliveryTimePredictor()
