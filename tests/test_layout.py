from app.extraction.layout import build_lines, normalize_glyphs, primary_source
from app.extraction.rules.labeled import match_labels
from app.extraction.rules.parties import block_label
from app.schemas.document import DocumentRepresentation
from tests import invoice_factory as factory
from tests.invoice_factory import InvoiceLayout, Text


def _doc(words, source="native_pdf", space="pdf_points"):
    return DocumentRepresentation(
        document_id="doc_" + "3" * 32, filename="t.pdf", page_count=1, source_type="digital",
        pages=[{"page_number": 1, "page_type": "digital", "width": 595, "height": 842,
                "words": [{"text": t, "bbox": {"x0": x0, "y0": y0, "x1": x1, "y1": y0 + 10},
                           "extraction_method": source, "coordinate_space": space,
                           "confidence": None if source == "native_pdf" else 0.9}
                          for t, x0, y0, x1 in words]}])


def test_groups_words_into_lines_and_segments():
    doc = _doc([("Subtotal", 380, 100, 420), ("1,000.00", 500, 101, 545),
                ("Unit", 50, 130, 70), ("Price", 73, 130, 98)])
    lines = build_lines(doc)
    assert [ln.text for ln in lines] == ["Subtotal   1,000.00", "Unit Price"]
    assert [s.text for s in lines[0].segments] == ["Subtotal", "1,000.00"]
    ev = lines[0].evidence(11, 19)
    assert ev.text == "1,000.00" and ev.bbox.x0 == 500 and ev.coordinate_space == "pdf_points"


def test_glyph_normalization():
    assert normalize_glyphs("INV­2024‑1") == "INV-2024-1"
    assert normalize_glyphs("1 234") == "1 234"


def test_hybrid_ocr_duplicates_suppressed_only_with_dpi():
    layout = InvoiceLayout().add(Text(50, 100, "Invoice Number: A-1"))
    doc = factory.hybrid_document(layout, dpi=200)
    assert {ln.source for ln in build_lines(doc, render_dpi=200)} == {"native_pdf"}
    assert {ln.source for ln in build_lines(doc)} == {"native_pdf", "tesseract"}


def test_primary_source_prefers_native_text():
    doc = factory.hybrid_document(factory.us_invoice())
    assert primary_source(build_lines(doc), 1) == "native_pdf"
    ocr = factory.simulated_ocr_document(factory.us_invoice())
    assert primary_source(build_lines(ocr, 200), 1) == "tesseract"


def test_specific_labels_beat_generic_ones():
    fields = lambda text: [m.spec.field for m in match_labels(text)]  # noqa: E731
    assert fields("Due Date: 1.2.2024") == ["due_date"]
    assert fields("Sub-total 10.00") == ["subtotal"]
    assert fields("Total Tax 1.00") == ["tax_total"]
    assert fields("Total incl. VAT 1.00") == ["total_amount"]
    assert fields("VAT No: DE123456789") == ["_tax_id"]
    assert fields("P.O. Box 12") == ["_ignore"]
    assert fields("Invoice No: 7") == ["invoice_number"]
    assert fields("Printed Date : 05-12-2026") == ["_ignore"]
    assert fields("Rechnungsnummer: 7") == []  # English only
    # Labels never span separate columns (three-space segment separator).
    assert fields("Date   Due Date") == ["invoice_date", "due_date"]


def test_block_labels():
    assert block_label("Bill To:")[0] == "customer"
    assert block_label("Sold To:")[0] == "customer"
    assert block_label("Supplier's Ref") is None
    assert block_label("From")[0] == "vendor"
    assert block_label("Customer No: 123") is None
    assert block_label("Ship To:")[0] == "other"
