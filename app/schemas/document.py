from typing import Literal
from pydantic import BaseModel, Field

PageType = Literal["digital", "scanned", "hybrid", "unknown"]

class BoundingBox(BaseModel):
    x0: float
    y0: float
    x1: float
    y1: float

class WordEvidence(BaseModel):
    text: str
    bbox: BoundingBox
    confidence: float | None = Field(default=None, ge=0, le=1)
    extraction_method: Literal["native_pdf", "tesseract", "paddleocr"]
    coordinate_space: Literal["pdf_points", "rendered_pixels"]
    block_number: int | None = None
    paragraph_number: int | None = None
    line_number: int | None = None
    word_number: int | None = None

class PageRepresentation(BaseModel):
    page_number: int
    page_type: PageType
    width: float
    height: float
    coordinate_space: Literal["pdf_points"] = "pdf_points"
    native_text: str = ""
    ocr_text: str = ""
    text: str = ""
    words: list[WordEvidence] = Field(default_factory=list)
    extraction_methods: list[str] = Field(default_factory=list)
    rendered_image: str | None = None
    classification_signals: dict = Field(default_factory=dict)

class DocumentRepresentation(BaseModel):
    document_id: str
    filename: str
    page_count: int
    source_type: Literal["digital", "scanned", "hybrid", "mixed", "unknown"]
    pages: list[PageRepresentation]
    processing_warnings: list[str] = Field(default_factory=list)
