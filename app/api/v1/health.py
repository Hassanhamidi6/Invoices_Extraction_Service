from fastapi import APIRouter
from app.config import get_settings
from app.ocr.tesseract_engine import is_tesseract_available

router = APIRouter(tags=["health"])

@router.get("/health")
def health():
    settings = get_settings()
    available = is_tesseract_available(settings.tesseract_cmd)
    return {
        "status": "ok" if available or not settings.ocr_enabled else "degraded",
        "app_name": settings.app_name, "version": settings.app_version,
        "ocr_enabled": settings.ocr_enabled,
        "tesseract_available": available
    }
