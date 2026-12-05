import pytest
from app.document.pdf_validator import validate_pdf, PDFValidationError
from app.document.pdf_classifier import classify_pdf_pages
from app.document.pdf_reader import extract_pdf_pages
from app.document.pdf_renderer import render_pdf_page
from app.document.document_builder import build_document_representation

def test_valid_pdf_and_native_text(digital_pdf):
    info = validate_pdf(digital_pdf, max_pages=10, max_file_size_bytes=5_000_000)
    assert info["page_count"] == 1
    pages = extract_pdf_pages(digital_pdf)
    assert "INV-2026-001" in pages[0]["native_text"]
    assert any(w["text"] == "Invoice" for w in pages[0]["native_words"])
    assert pages[0]["native_words"][0]["coordinate_space"] == "pdf_points"

def test_rejects_non_pdf(tmp_path):
    path = tmp_path / "fake.pdf"
    path.write_text("not a pdf")
    with pytest.raises(PDFValidationError):
        validate_pdf(path, max_pages=10, max_file_size_bytes=10000)

def test_classifies_text_page(digital_pdf):
    pages = classify_pdf_pages(digital_pdf, min_digital_text_chars=10)
    assert pages[0]["page_type"] == "digital"

def test_blank_page_unknown(blank_pdf):
    assert classify_pdf_pages(blank_pdf)[0]["page_type"] == "unknown"

def test_render_page(digital_pdf, tmp_path):
    target = tmp_path / "render" / "page.png"
    result = render_pdf_page(digital_pdf, 1, target, dpi=120)
    assert target.exists() and result["width"] > 0

def test_unified_representation(digital_pdf):
    classifications = classify_pdf_pages(digital_pdf, min_digital_text_chars=10)
    native = extract_pdf_pages(digital_pdf)
    result = build_document_representation(
        document_id="doc_test", filename="invoice.pdf",
        page_classifications=classifications, native_pages=native,
        rendered_pages={}, ocr_pages={})
    assert result.source_type == "digital"
    assert "INV-2026-001" in result.pages[0].text
