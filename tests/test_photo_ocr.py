"""PaddleOCR word conversion and layout handling of photographed / curved pages.

None of these tests need PaddleOCR itself, models or the network: PaddleOCR results are
plain dicts and are faked here.
"""
from app.config import Settings
from app.extraction.base import ExtractionContext
from app.extraction.layout import LayoutWord, align_rows_to_anchors, build_lines
from app.extraction.normalization.hints import infer_format_hints
from app.extraction.rules.parties import _row_text, find_blocks
from app.extraction.rules.tables import extract_line_items
from app.extraction.rules.extractor import RuleBasedExtractor
from app.ocr.paddle_engine import _merge, _word_band, paddle_result_to_words
from app.schemas.document import DocumentRepresentation
from app.schemas.invoice import FormatHints
from app.services import processing_service


def _doc(words, source="paddleocr"):
    """words: (text, x0, y0, x1, y1, ocr_line)."""
    space = "pdf_points" if source == "native_pdf" else "rendered_pixels"
    return DocumentRepresentation(
        document_id="doc_" + "7" * 32, filename="t.pdf", page_count=1, source_type="scanned",
        pages=[{"page_number": 1, "page_type": "scanned", "width": 595, "height": 842,
                "words": [{"text": t, "bbox": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                           "extraction_method": source, "coordinate_space": space,
                           "confidence": None if source == "native_pdf" else 0.95,
                           "block_number": 1, "paragraph_number": 1, "line_number": ln}
                          for t, x0, y0, x1, y1, ln in words]}])


# --- PaddleOCR result conversion ---------------------------------------------------

def test_merge_joins_pieces_split_only_at_spaces():
    box = lambda x0, x1: [x0, 0, x1, 10]  # noqa: E731
    merged = _merge([("Invoice", box(0, 50)), (" ", box(50, 55)), ("No", box(55, 70)),
                     (".", box(70, 73)), (" 09", box(80, 95)), ("/", box(95, 99)),
                     ("03", box(99, 112))])
    assert [w for w, _ in merged] == ["Invoice", "No.", "09/03"]
    assert merged[2][1] == [80, 0, 112, 10]


def test_word_band_follows_a_tilted_line_polygon():
    # Line rising 20 px from left (x=0) to right (x=200); text 30 px tall.
    poly = [(0, 40), (200, 20), (200, 50), (0, 70)]
    assert _word_band(poly, [0, 0, 20, 0], [0, 20, 200, 70]) == (39.0, 69.0)
    assert _word_band(poly, [180, 0, 200, 0], [0, 20, 200, 70]) == (21.0, 51.0)
    # Unusable polygon: fall back to the axis-aligned line box.
    assert _word_band(None, [0, 0, 20, 0], [0, 20, 200, 70]) == (20.0, 70.0)


def test_paddle_result_to_words():
    result = {
        "rec_texts": ["Invoice No. 12", "   ", "Total 9.99"],
        "rec_scores": [0.98, 0.5, 1.2],
        "rec_boxes": [[10, 10, 150, 30], [0, 0, 1, 1], [10, 50, 110, 70]],
        "rec_polys": [[(10, 10), (150, 10), (150, 30), (10, 30)], None,
                      [(10, 50), (110, 50), (110, 70), (10, 70)]],
        "text_word": [["Invoice", " ", "No", ".", " ", "12"], [], None],
        "text_word_boxes": [[[10, 12, 70, 14], [70, 12, 75, 14], [75, 12, 95, 14],
                             [95, 12, 98, 14], [98, 12, 110, 14], [110, 12, 125, 14]], [], None],
    }
    words = paddle_result_to_words(result)
    assert [w["text"] for w in words] == ["Invoice", "No.", "12", "Total", "9.99"]
    first = words[0]
    # Height comes from the line polygon, not the collapsed 2 px word box.
    assert first["bbox"] == {"x0": 10.0, "y0": 10.0, "x1": 70.0, "y1": 30.0}
    assert first["extraction_method"] == "paddleocr"
    assert first["coordinate_space"] == "rendered_pixels"
    assert {w["line_number"] for w in words[:3]} == {1} and words[3]["line_number"] == 3
    assert words[3]["confidence"] == 1.0  # clamped
    # No word boxes: words are spread proportionally over the line box.
    assert words[3]["bbox"]["x0"] == 10.0 and words[4]["bbox"]["x1"] == 110.0


def test_resolve_ocr_engine(monkeypatch):
    monkeypatch.setattr(processing_service, "is_tesseract_available", lambda cmd: True)
    monkeypatch.setattr(processing_service, "is_paddle_available", lambda: True)
    assert processing_service.resolve_ocr_engine(Settings(ocr_engine="auto")) == "paddleocr"
    assert processing_service.resolve_ocr_engine(Settings(ocr_engine="tesseract")) == "tesseract"
    assert processing_service.resolve_ocr_engine(Settings(ocr_enabled=False)) is None
    monkeypatch.setattr(processing_service, "is_paddle_available", lambda: False)
    assert processing_service.resolve_ocr_engine(Settings(ocr_engine="auto")) == "tesseract"
    assert processing_service.resolve_ocr_engine(Settings(ocr_engine="paddleocr")) is None


def test_paddle_unwarping_only_for_scanned_pages():
    settings = Settings(paddle_doc_unwarping=True)
    assert processing_service._paddle_config(settings, "scanned").doc_unwarping
    assert not processing_service._paddle_config(settings, "hybrid").doc_unwarping
    assert not processing_service._paddle_config(Settings(), "scanned").doc_unwarping


# --- Curved photo: column drift -----------------------------------------------------

def _curved_table(rows: int = 20, top_drift: float = 23.0):
    """A photographed table whose price column sits up to half a row below its row at
    the top of the page, drifting to level at the bottom (as with a curled page)."""
    words, line = [], 0
    for k in range(rows):
        y = 100 + 46 * k
        drift = top_drift * (1 - k / (rows - 1))
        line += 1
        words.append((str(k + 1), 50, y - 14, 66, y + 16, line))          # row number
        line += 1
        words += [(f"ITEM{k}", 500, y - 15, 600, y + 15, line),
                  ("BOX", 620, y - 15, 680, y + 15, line),
                  ("12/28", 700, y - 15, 780, y + 15, line)]               # description
        line += 1
        words.append((f"{k + 1}.00", 1290, y + drift - 15, 1350, y + drift + 15, line))
        line += 1
        words.append((f"{k + 1}0.00", 1470, y + drift / 3 - 15, 1530, y + drift / 3 + 15, line))
    return words


def test_curved_photo_rows_keep_their_prices():
    lines = build_lines(_doc(_curved_table()), render_dpi=200)
    assert len(lines) == 20
    for k, line in enumerate(lines):
        assert line.text.split() == [str(k + 1), f"ITEM{k}", "BOX", "12/28",
                                     f"{k + 1}.00", f"{k + 1}0.00"]


def test_level_rows_are_left_alone():
    doc = _doc(_curved_table(top_drift=0.0))
    layout_words = [LayoutWord(text=w.text, x0=w.bbox.x0, y0=w.bbox.y0, x1=w.bbox.x1,
                               y1=w.bbox.y1, confidence=0.9, source="paddleocr",
                               coordinate_space="rendered_pixels", page=1,
                               ocr_line=(1, 1, w.line_number)) for w in doc.pages[0].words]
    assert align_rows_to_anchors(layout_words) == 0
    assert all(w.group_y is None for w in layout_words)


# --- Tables: split header, row-number column, description boundary ------------------

def test_split_header_and_unlabeled_row_numbers():
    words = [
        ("Qty.", 55, 100, 75, 110, 0), ("Description", 150, 100, 210, 110, 0),
        ("Amount", 470, 104, 510, 114, 0),
        ("Unit", 380, 113, 400, 123, 0), ("Price", 403, 113, 430, 123, 0),
        ("1", 20, 140, 25, 150, 0), ("2", 62, 140, 67, 150, 0),
        ("WIDGET", 150, 140, 190, 150, 0), ("A", 193, 140, 200, 150, 0),
        ("BOX", 300, 140, 325, 150, 0),
        ("5.00", 400, 140, 425, 150, 0), ("10.00", 485, 140, 510, 150, 0),
        ("2", 20, 160, 25, 170, 0), ("3", 62, 160, 67, 170, 0),
        ("GADGET", 150, 160, 190, 170, 0),
        ("4.00", 400, 160, 425, 170, 0), ("12.00", 485, 160, 510, 170, 0),
    ]
    items, _, meta = extract_line_items(build_lines(_doc(words, source="native_pdf")),
                                        FormatHints(decimal_separator="."))
    assert meta["line_item_method"] == "table_header"
    got = [(i.cells["quantity"].raw_value, i.cells["description"].raw_value,
            i.cells["unit_price"].raw_value, i.cells["amount"].raw_value) for i in items]
    assert got == [("2", "WIDGET A BOX", "5.00", "10.00"), ("3", "GADGET", "4.00", "12.00")]


# --- Format hints and letterhead ----------------------------------------------------

def test_us_address_implies_month_first_dates():
    hints = infer_format_hints(["BLOOMFIELD, NJ 07003", "Invoice Date 09/03/2024"])
    assert hints.date_order == "MDY"
    assert infer_format_hints(["Riyadh 12345", "Invoice Date 09/03/2024"]).date_order is None
    # Unambiguous dates still win over the address hint.
    assert infer_format_hints(["Austin, TX 78701", "Date 25/03/2024"]).date_order == "DMY"


def test_widely_spaced_logo_words_form_one_vendor_name():
    words = [("Mega", 100, 10, 260, 60, 1), ("Sales", 330, 12, 500, 62, 2),
             ("(973)558-5648", 250, 70, 360, 82, 3),
             ("Invoice", 400, 200, 440, 212, 4), ("No.", 444, 200, 460, 212, 4),
             ("S1", 480, 200, 495, 212, 4),
             ("Total", 400, 400, 430, 412, 5), ("9.99", 480, 400, 500, 412, 5)]
    vendor = next(b for b in find_blocks(build_lines(_doc(words), render_dpi=200), set())
                  if b.party == "vendor")
    assert [_row_text(r) for r in vendor.rows][:2] == ["Mega Sales", "(973)558-5648"]


def test_us_address_currency_fallback():
    words = [("Invoice", 10, 10, 50, 20, 1), ("No:", 55, 10, 70, 20, 1), ("A1", 75, 10, 90, 20, 1),
             ("BLOOMFIELD,", 10, 40, 80, 50, 2), ("NJ", 85, 40, 95, 50, 2),
             ("07003", 100, 40, 130, 50, 2),
             ("Total", 10, 80, 40, 90, 3), ("12.50", 200, 80, 230, 90, 3)]
    doc = _doc(words, source="native_pdf")
    out = RuleBasedExtractor().extract(ExtractionContext(document=doc, hints=FormatHints()))
    currency = [c for c in out.fields if c.field == "currency"]
    assert [(c.raw_value, c.confidence) for c in currency] == [("USD", 0.6)]
    assert currency[0].notes == ["inferred from a US address"]
