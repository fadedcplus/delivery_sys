"""Точка входа. Запуск: python run.py"""
import uvicorn
from app.config import settings
from app.database import init_db, SessionLocal
from app.ml.data_generator import seed_historical_data

if __name__ == "__main__":
    print("[1/5] Инициализация БД...")
    init_db()

    print("[2/5] Создание тестовых пользователей...")
    from app.services.auth_service import create_default_users
    db = SessionLocal()
    try:
        create_default_users(db)
        print("[3/5] Инициализация логистической сети (склад + хабы)...")
        from app.seed import seed_logistics_network
        seed_logistics_network(db)
    finally:
        db.close()

    print("[4/5] Проверка обучающих данных...")
    seed_historical_data()

    print(f"[5/5] Сервер запущен: http://localhost:{settings.APP_PORT}")
    uvicorn.run("app.main:app", host=settings.APP_HOST,
                port=settings.APP_PORT, reload=settings.DEBUG)
