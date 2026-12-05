from fastapi import APIRouter
from app.config import get_settings
from app.ocr.paddle_engine import is_paddle_available
from app.ocr.tesseract_engine import is_tesseract_available
from app.services.processing_service import resolve_ocr_engine

router = APIRouter(tags=["health"])

@router.get("/health")
def health():
    settings = get_settings()
    engine = resolve_ocr_engine(settings)
    return {
        "status": "ok" if engine or not settings.ocr_enabled else "degraded",
        "app_name": settings.app_name, "version": settings.app_version,
        "ocr_enabled": settings.ocr_enabled,
        "ocr_engine": engine,
        "paddleocr_available": is_paddle_available(),
        "tesseract_available": is_tesseract_available(settings.tesseract_cmd)
    }
