from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from app.api.v1.documents import router as documents_router
from app.api.v1.health import router as health_router
from app.api.v1.invoices import router as invoices_router
from app.config import get_settings
from app.schemas.invoice import INVOICE_SCHEMA_VERSION

settings = get_settings()
app = FastAPI(
    title=settings.app_name, version=settings.app_version,
    description=("Self-hosted PDF invoice extraction: native PDF text, traditional OCR and "
                 "deterministic rules. No LLM and no remote AI API in this phase."))
# Let the test UI call the API when it is opened from a local file (Origin "null") or a local
# dev server such as VS Code Live Server. Only localhost origins are allowed.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(null|https?://(localhost|127\.0\.0\.1)(:\d+)?)$",
    allow_methods=["GET", "POST"], allow_headers=["*"])
app.include_router(health_router)
app.include_router(documents_router, prefix=settings.api_prefix)
app.include_router(invoices_router, prefix=settings.api_prefix)

@app.get("/")
def root():
    return {"name": settings.app_name, "version": settings.app_version,
            "invoice_schema_version": INVOICE_SCHEMA_VERSION,
            "docs": "/docs", "health": "/health", "ui": "/ui"}


@app.get("/ui", include_in_schema=False)
def test_ui():
    """Minimal browser page for manually testing invoice extraction."""
    return FileResponse(Path(__file__).parent / "static" / "index.html")
