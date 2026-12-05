from pathlib import Path
from app.document.document_builder import build_document_representation
from app.document.pdf_classifier import classify_pdf_pages
from app.document.pdf_reader import extract_pdf_pages
from app.document.pdf_renderer import render_pdf_page
from app.document.pdf_validator import validate_pdf
from app.ocr.ocr_processor import process_ocr
from app.ocr.paddle_engine import PaddleConfig, is_paddle_available
from app.ocr.tesseract_engine import is_tesseract_available

class ProcessingError(RuntimeError):
    pass


def resolve_ocr_engine(settings) -> str | None:
    """Pick the OCR engine: 'paddleocr', 'tesseract', or None if none is usable."""
    if not settings.ocr_enabled:
        return None
    if settings.ocr_engine in ("auto", "paddleocr") and is_paddle_available():
        return "paddleocr"
    if settings.ocr_engine == "paddleocr":
        return None
    return "tesseract" if is_tesseract_available(settings.tesseract_cmd) else None


def _paddle_config(settings, page_type: str) -> PaddleConfig:
    # Unwarping changes page geometry; on hybrid pages OCR words must line up with the
    # native PDF text, so only fully scanned pages are flattened.
    return PaddleConfig(det_model=settings.paddle_det_model, rec_model=settings.paddle_rec_model,
                        doc_unwarping=settings.paddle_doc_unwarping and page_type == "scanned",
                        max_side=settings.paddle_max_side,
                        cpu_threads=settings.paddle_cpu_threads)


def process_document(file_path: Path, *, document_id, filename, settings):
    validate_pdf(file_path, max_pages=settings.max_pdf_pages,
                 max_file_size_bytes=settings.max_file_size_bytes)
    classifications = classify_pdf_pages(
        file_path, min_digital_text_chars=settings.min_digital_text_chars)
    native_pages = extract_pdf_pages(file_path)
    to_ocr = [p for p in classifications
              if p["page_type"] in {"scanned", "hybrid", "unknown"}]
    engine = resolve_ocr_engine(settings) if to_ocr else None
    if to_ocr and settings.ocr_enabled and engine is None:
        wanted = ("PaddleOCR (pip install paddlepaddle paddleocr)"
                  if settings.ocr_engine == "paddleocr"
                  else "an OCR engine: PaddleOCR or Tesseract (or configure TESSERACT_CMD)")
        raise ProcessingError(f"Image-based pages need {wanted}, but none was found.")
    rendered, ocr_results = {}, {}
    for item in to_ocr:
        number = item["page_number"]
        path = settings.render_dir / document_id / f"page_{number}.png"
        rendered[number] = render_pdf_page(
            file_path, number, path, dpi=settings.pdf_render_dpi)
        if engine:
            ocr_results[number] = process_ocr(
                path, language=settings.ocr_languages, engine=engine,
                paddle_config=_paddle_config(settings, item["page_type"]))
    result = build_document_representation(
        document_id=document_id, filename=filename,
        page_classifications=classifications, native_pages=native_pages,
        rendered_pages=rendered, ocr_pages=ocr_results)
    if to_ocr and not engine:
        result.processing_warnings.append(
            "OCR disabled or unavailable; image-based text was not recognized.")
    return result
