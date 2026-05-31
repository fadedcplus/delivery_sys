"""API управления ML-моделью."""
from fastapi import APIRouter, Depends, BackgroundTasks, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.ml.trainer import DeliveryTimeTrainer
from app.ml.predictor import predictor

router = APIRouter(prefix="/api/ml", tags=["ml"])
_status = {"running": False, "last_result": None}


@router.post("/retrain")
def retrain_model(bg: BackgroundTasks, db: Session = Depends(get_db)):
    if _status["running"]:
        raise HTTPException(409, "Обучение уже запущено")
    def _train():
        _status["running"] = True
        try:
            from app.database import SessionLocal
            bg_db = SessionLocal()
            try:
                result = DeliveryTimeTrainer().train(bg_db)
                predictor.reload()
                _status["last_result"] = result
            finally:
                bg_db.close()
        except Exception as e:
            _status["last_result"] = {"error": str(e)}
        finally:
            _status["running"] = False
    bg.add_task(_train)
    return {"message": "Обучение запущено"}


@router.get("/status")
def ml_status():
    return {"training_running": _status["running"],
            "last_result": _status["last_result"],
            "model_ready": predictor.is_ready(),
            "model_meta": predictor.meta}
