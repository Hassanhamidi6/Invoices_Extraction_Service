"""Layout variants seen on real invoices: stacked (multi-line) column headers, stacked
party labels, values beside their label, identifier labels, item names that look like
currency codes."""
from app.extraction.base import ExtractionContext
from app.extraction.layout import build_lines, join_stacked_labels
from app.extraction.rules.extractor import RuleBasedExtractor
from app.extraction.rules.parties import _row_text, block_label, find_blocks
from app.extraction.rules.tables import extract_line_items
from app.schemas.document import DocumentRepresentation
from app.schemas.invoice import FormatHints


def _doc(words):
    """words: (text, x0, y0, x1, y1) in PDF points."""
    return DocumentRepresentation(
        document_id="doc_" + "8" * 32, filename="t.pdf", page_count=1, source_type="digital",
        pages=[{"page_number": 1, "page_type": "digital", "width": 900, "height": 1200,
                "words": [{"text": t, "bbox": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                           "extraction_method": "native_pdf", "coordinate_space": "pdf_points",
                           "confidence": None, "block_number": 1, "paragraph_number": 1,
                           "line_number": 1} for t, x0, y0, x1, y1 in words]}])


def _items(words):
    items, _, meta = extract_line_items(build_lines(_doc(words)), FormatHints(decimal_separator="."))
    return [{k: c.raw_value for k, c in i.cells.items()} for i in items], meta


def test_header_with_extra_columns_and_stacked_net_amount():
    # S.No | Description of Goods | Quantity | Rate | Amount | Disc% | Discount | Net / Amount
    header = [("S.No", 10, 100, 30, 110), ("Description", 120, 100, 175, 110), ("of", 178, 100, 186, 110),
              ("Goods", 189, 100, 215, 110), ("Quantity", 300, 100, 340, 110), ("Rate", 360, 100, 380, 110),
              ("Amount", 420, 100, 455, 110), ("Disc%", 470, 100, 495, 110),
              ("Discount", 510, 100, 550, 110), ("Net", 570, 96, 588, 106),
              ("Amount", 570, 106, 605, 116)]
    row = [("1", 15, 125, 20, 135), ("BBQ", 60, 125, 80, 135), ("Large", 83, 125, 108, 135),
           ("1", 318, 125, 323, 135), ("1100.00", 355, 125, 390, 135), ("1100.00", 420, 125, 455, 135),
           ("0.00", 472, 125, 492, 135), ("0.00", 515, 125, 535, 135), ("1100.00", 570, 125, 605, 135)]
    items, meta = _items(header + row)
    assert meta["line_item_method"] == "table_header"
    assert items == [{"description": "BBQ Large", "quantity": "1", "unit_price": "1100.00",
                      "amount": "1100.00"}]


def test_three_line_stacked_header_with_right_aligned_counts():
    # NUMBER / OF CTNS / SHIPPED | DOZEN / PER / CTN. | TOTAL / DOZEN / SHIPPED | PRICE | EXTENSION
    header = [("NUMBER", 400, 90, 440, 100), ("DOZEN", 460, 90, 490, 100), ("TOTAL", 510, 90, 540, 100),
              ("DESCRIPTION", 20, 102, 90, 112), ("ITEM", 250, 102, 270, 112), ("NO.", 274, 102, 290, 112),
              ("OF", 402, 102, 412, 112), ("CTNS", 416, 102, 440, 112), ("PER", 465, 102, 485, 112),
              ("DOZEN", 510, 102, 540, 112), ("PRICE", 560, 102, 590, 112),
              ("EXTENSION", 640, 102, 700, 112),
              ("SHIPPED", 400, 114, 442, 124), ("CTN.", 466, 114, 486, 124),
              ("SHIPPED", 508, 114, 548, 124)]
    rows = [[("ROSE/SHELL", 20, 140, 70, 150), ("HOOKS", 74, 140, 104, 150), ("71", 260, 140, 272, 150),
             ("1", 444, 140, 449, 150), ("9", 491, 140, 496, 150), ("9", 545, 140, 550, 150),
             ("9.60", 565, 140, 585, 150), ("86.40", 675, 140, 700, 150)],
            [("PROMO", 20, 160, 50, 170), ("LINERS", 54, 160, 84, 170), ("261", 255, 160, 272, 170),
             ("CLR", 320, 160, 340, 170), ("4", 444, 160, 449, 170), ("3", 491, 160, 496, 170),
             ("12", 540, 160, 550, 170), ("15.60", 560, 160, 585, 170), ("187.20", 670, 160, 700, 170)]]
    items, _ = _items(header + rows[0] + rows[1])
    assert items == [
        {"description": "ROSE/SHELL HOOKS", "quantity": "9", "unit_price": "9.60", "amount": "86.40"},
        {"description": "PROMO LINERS CLR", "quantity": "12", "unit_price": "15.60", "amount": "187.20"}]


def test_stacked_bill_to_label_with_value_beside_it():
    words = [("BETTER", 200, 20, 260, 40), ("HOME", 265, 20, 315, 40), ("CORP.", 320, 20, 370, 40),
             ("BILL", 20, 100, 45, 110), ("JERSEY", 100, 100, 140, 110), ("PLAZA", 144, 100, 175, 110),
             ("LLC", 179, 100, 198, 110), ("TERMS", 300, 100, 335, 110),
             ("TO", 20, 113, 35, 123), ("12", 100, 113, 110, 123), ("ARLINGTON", 114, 113, 170, 123),
             ("AVE", 174, 113, 195, 123),
             ("BLOOMFIELD,", 100, 126, 165, 136), ("NJ", 169, 126, 182, 136), ("07003", 186, 126, 215, 136),
             ("NET", 300, 126, 320, 136), ("30", 324, 126, 336, 136)]
    lines = join_stacked_labels(build_lines(_doc(words)))
    assert any(ln.text.startswith("BILL TO") for ln in lines)
    customer = next(b for b in find_blocks(lines, set()) if b.party == "customer")
    assert [_row_text(r) for r in customer.rows] == [
        "JERSEY PLAZA LLC", "12 ARLINGTON AVE", "BLOOMFIELD, NJ 07003"]


def test_identifier_labels_are_not_party_blocks():
    assert block_label("VENDOR NO.   L2307") is None
    assert block_label("CUSTOMER NO.") is None
    assert block_label("Client ID: 77") is None
    assert block_label("Vendor:")[0] == "vendor"
    assert block_label("Customer")[0] == "customer"


def test_total_invoice_label_and_item_names_are_not_currencies():
    words = [("INVOICE", 400, 10, 450, 20), ("NO", 454, 10, 470, 20), ("07294", 474, 10, 510, 20),
             ("DESCRIPTION", 20, 100, 90, 110), ("PRICE", 400, 100, 430, 110),
             ("EXTENSION", 500, 100, 560, 110),
             ("RUB", 20, 120, 40, 130), ("BATH", 44, 120, 70, 130), ("MAT", 74, 120, 94, 130),
             ("19.80", 400, 120, 425, 130), ("59.40", 530, 120, 560, 130),
             ("TOTAL", 400, 200, 430, 210), ("INVOICE", 434, 200, 470, 210),
             ("$59.40", 520, 200, 560, 210)]
    out = RuleBasedExtractor().extract(ExtractionContext(document=_doc(words), hints=FormatHints()))
    total = [c for c in out.fields if c.field == "total_amount"]
    currency = [c.raw_value for c in out.fields if c.field == "currency"]
    assert total and total[0].raw_value == "$59.40"
    assert currency == ["USD"]


def test_item_codes_in_the_table_do_not_set_currency():
    words = [("DESCRIPTION", 20, 100, 90, 110), ("QTY", 300, 100, 320, 110),
             ("PRICE", 400, 100, 430, 110), ("AMOUNT", 500, 100, 540, 110),
             ("RUB", 20, 120, 40, 130), ("MAT", 44, 120, 64, 130), ("2", 310, 120, 315, 130),
             ("10.00", 400, 120, 425, 130), ("20.00", 515, 120, 540, 130),
             ("TOTAL", 400, 200, 430, 210), ("20.00", 515, 200, 540, 210)]
    out = RuleBasedExtractor().extract(ExtractionContext(document=_doc(words), hints=FormatHints()))
    assert not [c for c in out.fields if c.field == "currency"]
