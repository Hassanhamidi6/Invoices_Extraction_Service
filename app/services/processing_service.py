from pathlib import Path
from app.document.document_builder import build_document_representation
from app.document.pdf_classifier import classify_pdf_pages
from app.document.pdf_reader import extract_pdf_pages
from app.document.pdf_renderer import render_pdf_page
from app.document.pdf_validator import validate_pdf
from app.ocr.ocr_processor import process_ocr
from app.ocr.tesseract_engine import is_tesseract_available

class ProcessingError(RuntimeError):
    pass

def process_document(file_path: Path, *, document_id, filename, settings):
    validate_pdf(file_path, max_pages=settings.max_pdf_pages,
                 max_file_size_bytes=settings.max_file_size_bytes)
    classifications = classify_pdf_pages(
        file_path, min_digital_text_chars=settings.min_digital_text_chars)
    native_pages = extract_pdf_pages(file_path)
    to_ocr = [p for p in classifications
              if p["page_type"] in {"scanned", "hybrid", "unknown"}]
    available = settings.ocr_enabled and is_tesseract_available(settings.tesseract_cmd)
    if to_ocr and settings.ocr_enabled and not available:
        raise ProcessingError(
            "Tesseract is required for image-based pages but was not found. "
            "Install it or configure TESSERACT_CMD.")
    rendered, ocr_results = {}, {}
    for item in to_ocr:
        number = item["page_number"]
        path = settings.render_dir / document_id / f"page_{number}.png"
        rendered[number] = render_pdf_page(
            file_path, number, path, dpi=settings.pdf_render_dpi)
        if available:
            ocr_results[number] = process_ocr(
                path, language=settings.ocr_languages)
    result = build_document_representation(
        document_id=document_id, filename=filename,
        page_classifications=classifications, native_pages=native_pages,
        rendered_pages=rendered, ocr_pages=ocr_results)
    if to_ocr and not available:
        result.processing_warnings.append(
            "OCR disabled or unavailable; image-based text was not recognized.")
    return result
