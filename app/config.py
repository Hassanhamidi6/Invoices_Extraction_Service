from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "Intelligent Invoice Extraction API"
    app_version: str = "0.3.0"
    api_prefix: str = "/api/v1"
    storage_dir: Path = Path("storage")
    max_file_size_mb: int = Field(default=25, ge=1, le=250)
    max_pdf_pages: int = Field(default=100, ge=1, le=1000)
    pdf_render_dpi: int = Field(default=200, ge=72, le=400)
    min_digital_text_chars: int = Field(default=30, ge=1)
    ocr_languages: str = "eng"
    tesseract_cmd: str | None = None
    ocr_enabled: bool = True
    # OCR engine: "auto" = PaddleOCR when installed, else Tesseract.
    ocr_engine: Literal["auto", "paddleocr", "tesseract"] = "auto"
    paddle_det_model: str = "PP-OCRv5_mobile_det"
    paddle_rec_model: str = "en_PP-OCRv5_mobile_rec"
    paddle_doc_unwarping: bool = Field(
        default=False, description="Flatten curved pages (scanned pages only). Off by default: "
                                   "on photos it can tilt table rows and break row grouping.")
    paddle_max_side: int = Field(default=1280, ge=640, le=4096)
    paddle_cpu_threads: int = Field(default=0, ge=0, description="0 = all cores (max 8).")
    # Phase 3: invoice field extraction
    invoice_extractors: str = Field(
        default="rule_based", description="Comma-separated registered extractor names.")
    review_confidence_threshold: float = Field(default=0.80, ge=0, le=1)
    validation_tolerance: Decimal = Field(default=Decimal("0.02"), ge=0)
    escalation_enabled: bool = True
    persist_invoice_results: bool = True

    model_config = SettingsConfigDict(env_file=".env", extra="ignore",
                                      env_file_encoding="utf-8")

    @field_validator("tesseract_cmd", mode="before")
    @classmethod
    def empty_path_to_none(cls, value):
        return value or None

    @property
    def upload_dir(self):
        return self.storage_dir / "uploads"

    @property
    def render_dir(self):
        return self.storage_dir / "rendered"

    @property
    def results_dir(self):
        return self.storage_dir / "results"

    @property
    def invoice_extractor_names(self) -> list[str]:
        return [n.strip() for n in self.invoice_extractors.split(",") if n.strip()]

    @property
    def max_file_size_bytes(self):
        return self.max_file_size_mb * 1024 * 1024

    def ensure_directories(self):
        for path in (self.storage_dir, self.upload_dir, self.render_dir, self.results_dir):
            path.mkdir(parents=True, exist_ok=True)

@lru_cache
def get_settings():
    settings = Settings()
    settings.ensure_directories()
    return settings
