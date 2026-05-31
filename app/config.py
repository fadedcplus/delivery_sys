"""Конфигурация приложения."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME:   str   = "DeliverySystem"
    APP_HOST:   str   = "0.0.0.0"
    APP_PORT:   int   = 8000
    DEBUG:      bool  = True
    DATABASE_URL: str = "sqlite:///./data/delivery.db"
    SECRET_KEY: str   = "change-me-in-production"   # обязательно задать в .env!
    GA_POPULATION_SIZE: int   = 200
    GA_GENERATIONS:     int   = 500
    GA_MUTATION_RATE:   float = 0.05
    GA_ELITE_SIZE:      int   = 40
    ML_MODEL_PATH:       str  = "models_saved/"
    ML_RETRAIN_MIN_SAMPLES: int = 50


settings = Settings()
