"""
Обучение ML-модели прогнозирования времени доставки.
Сравниваются LinearRegression, RandomForest, XGBoost.
Лучшая по RMSE модель сохраняется на диск.

Совместимо с Python 3.13, scikit-learn 1.6+, xgboost 2.1+
"""
import os
import json
import math
import joblib
import numpy as np
import pandas as pd
from datetime import datetime, timezone
from typing import Dict, Any

from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import train_test_split
from sklearn.metrics import mean_squared_error, mean_absolute_error, r2_score
from sklearn.preprocessing import StandardScaler

try:
    from xgboost import XGBRegressor
    XGBOOST_AVAILABLE = True
except ImportError:
    XGBOOST_AVAILABLE = False

from app.config import settings
from app.ml.features import FEATURE_NAMES, extract_features


class DeliveryTimeTrainer:

    def __init__(self):
        self.model_path = settings.ML_MODEL_PATH
        self.model = None
        self.scaler = None
        self.model_name = None
        os.makedirs(self.model_path, exist_ok=True)

    def prepare_dataset(self, db_session) -> pd.DataFrame:
        from app.models.order import Order, OrderStatus
        orders = (db_session.query(Order)
                  .filter(Order.status == OrderStatus.COMPLETED,
                          Order.actual_duration_min.isnot(None),
                          Order.route_distance_km.isnot(None))
                  .all())
        if len(orders) < settings.ML_RETRAIN_MIN_SAMPLES:
            raise ValueError(f"Мало данных: {len(orders)} (нужно минимум {settings.ML_RETRAIN_MIN_SAMPLES})")
        rows = []
        for o in orders:
            dep = o.started_at or o.created_at or datetime.now(timezone.utc)
            feats = extract_features(
                distance_km=o.route_distance_km,
                departure_time=dep,
                traffic_level=o.traffic_level or 0.5,
                weather_condition=o.weather_condition or "clear",
                cargo_weight=o.cargo_weight or 1.0,
                cargo_type=o.cargo_type.value if o.cargo_type else "standard",
                vehicle_speed_kmh=50.0,
            )
            row = dict(zip(FEATURE_NAMES, feats))
            row["target"] = o.actual_duration_min
            rows.append(row)
        return pd.DataFrame(rows)

    def train(self, db_session) -> Dict[str, Any]:
        df = self.prepare_dataset(db_session)
        X = df[FEATURE_NAMES].values
        y = df["target"].values
        X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)

        self.scaler = StandardScaler()
        X_tr_s = self.scaler.fit_transform(X_train)
        X_te_s = self.scaler.transform(X_test)

        candidates = {
            "LinearRegression": LinearRegression(),
            "RandomForest": RandomForestRegressor(
                n_estimators=100, max_depth=10, random_state=42, n_jobs=-1
            ),
        }
        if XGBOOST_AVAILABLE:
            # xgboost 2.x: убран параметр verbosity, используем silent
            candidates["XGBoost"] = XGBRegressor(
                n_estimators=200, max_depth=6, learning_rate=0.1,
                random_state=42
            )

        results = {}
        best_rmse, best_name, best_model = float("inf"), None, None

        for name, model in candidates.items():
            if name == "LinearRegression":
                model.fit(X_tr_s, y_train)
                y_pred = model.predict(X_te_s)
            else:
                model.fit(X_train, y_train)
                y_pred = model.predict(X_test)

            rmse = math.sqrt(mean_squared_error(y_test, y_pred))
            mae  = mean_absolute_error(y_test, y_pred)
            r2   = r2_score(y_test, y_pred)
            results[name] = {"rmse": round(rmse, 3), "mae": round(mae, 3), "r2": round(r2, 4)}
            print(f"  {name}: RMSE={rmse:.2f} мин  MAE={mae:.2f} мин  R²={r2:.4f}")
            if rmse < best_rmse:
                best_rmse, best_name, best_model = rmse, name, model

        print(f"🏆 Лучшая модель: {best_name}  RMSE={best_rmse:.2f}")
        self.model = best_model
        self.model_name = best_name
        joblib.dump(best_model, os.path.join(self.model_path, "model.pkl"))
        joblib.dump(self.scaler,  os.path.join(self.model_path, "scaler.pkl"))

        meta = {
            "model_name": best_name,
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "n_samples": len(df),
            "metrics": results,
        }
        with open(os.path.join(self.model_path, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        return meta
