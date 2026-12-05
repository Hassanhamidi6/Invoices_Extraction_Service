"""Realistic synthetic invoice generators for tests (no external services).

PDFs are drawn with PyMuPDF at explicit coordinates so layouts resemble real invoices
(header blocks, tables with right-aligned numbers, summary boxes). A TrueType font
is embedded when available so non-ASCII text (€, ü, é) round-trips.
"""
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from app.document.document_builder import build_document_representation
from app.document.pdf_classifier import classify_pdf_pages
from app.document.pdf_reader import extract_pdf_pages

_FONT_CANDIDATES = [
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
]
FONT_FILE = next((p for p in _FONT_CANDIDATES if Path(p).is_file()), None)
UNICODE_FONT_AVAILABLE = FONT_FILE is not None


@dataclass
class Text:
    x: float
    y: float
    text: str
    size: float = 10
    right: bool = False  # right-align at x


@dataclass
class InvoiceLayout:
    pages: list[list[Text]] = field(default_factory=lambda: [[]])

    def add(self, *items: Text, page: int = 0) -> "InvoiceLayout":
        while len(self.pages) <= page:
            self.pages.append([])
        self.pages[page].extend(items)
        return self


def _width(text: str, size: float) -> float:
    font = pymupdf.Font(fontfile=FONT_FILE) if FONT_FILE else pymupdf.Font("helv")
    return font.text_length(text, fontsize=size)


def render_pdf(layout: InvoiceLayout, path: Path) -> Path:
    doc = pymupdf.open()
    for items in layout.pages:
        page = doc.new_page(width=595, height=842)
        kwargs = {"fontname": "F0", "fontfile": FONT_FILE} if FONT_FILE else {"fontname": "helv"}
        for item in items:
            x = item.x - _width(item.text, item.size) if item.right else item.x
            page.insert_text((x, item.y), item.text, fontsize=item.size, **kwargs)
    doc.save(path)
    doc.close()
    return path


def document_from_pdf(path: Path, document_id: str = "doc_" + "0" * 32):
    classifications = classify_pdf_pages(path, min_digital_text_chars=10)
    native = extract_pdf_pages(path)
    return build_document_representation(
        document_id=document_id, filename=path.name, page_classifications=classifications,
        native_pages=native, rendered_pages={}, ocr_pages={})


# ---------------------------------------------------------------------------------------
# Layout library
# ---------------------------------------------------------------------------------------

def _table(rows, y, cols, header, size=9.5, line_gap=16):
    """cols: x positions [desc, qty, price, amount] (numeric columns right-aligned)."""
    items = [Text(cols[0], y, header[0], size)]
    items += [Text(x, y, h, size, right=True) for x, h in zip(cols[1:], header[1:])]
    y += line_gap + 4
    for row in rows:
        desc_lines = row[0] if isinstance(row[0], list) else [row[0]]
        items.append(Text(cols[0], y, desc_lines[0], size))
        items += [Text(x, y, v, size, right=True) for x, v in zip(cols[1:], row[1:]) if v]
        for extra in desc_lines[1:]:
            y += line_gap - 3
            items.append(Text(cols[0], y, extra, size))
        y += line_gap
    return items, y


def us_invoice(**overrides) -> InvoiceLayout:
    """English/US invoice: labeled blocks, MM/DD/YYYY, $ amounts, tax + discount + shipping."""
    o = dict(number="INV-2024-0042", date="03/15/2024", due="04/14/2024",
             subtotal="$1,250.00", discount="-$50.00", tax="$96.00", shipping="$25.00",
             total="$1,321.00",
             rows=[("Website design services", "10", "$95.00", "$950.00"),
                   ("Hosting (annual plan)", "1", "$240.00", "$240.00"),
                   ("Domain registration", "2", "$30.00", "$60.00")])
    o.update(overrides)
    layout = InvoiceLayout()
    layout.add(
        Text(50, 60, "Northwind Digital LLC", 18),
        Text(50, 80, "1200 Market Street, Suite 400"),
        Text(50, 93, "San Francisco, CA 94103"),
        Text(50, 106, "billing@northwinddigital.com"),
        Text(50, 119, "Tax ID: 94-1234567"),
        Text(545, 60, "INVOICE", 22, right=True),
        Text(380, 95, f"Invoice Number: {o['number']}"),
        Text(380, 109, f"Invoice Date: {o['date']}"),
        Text(380, 123, f"Due Date: {o['due']}"),
        Text(380, 137, "Payment Terms: Net 30"),
        Text(50, 170, "Bill To:", 11),
        Text(50, 185, "Contoso Retail Inc."),
        Text(50, 198, "45 Lakeview Avenue"),
        Text(50, 211, "Chicago, IL 60601"),
        Text(50, 224, "ap@contoso-retail.com"),
    )
    items, y = _table(o["rows"], 270, [50, 340, 440, 545],
                      ["Description", "Qty", "Unit Price", "Amount"])
    layout.add(*items)
    y += 20
    summary = [("Subtotal", o["subtotal"]), ("Discount", o["discount"]),
               ("Sales Tax (8%)", o["tax"]), ("Shipping", o["shipping"]),
               ("Total", o["total"])]
    for label, value in summary:
        if value is None:
            continue
        layout.add(Text(380, y, label), Text(545, y, value, right=True))
        y += 16
    layout.add(Text(50, 780, "Thank you for your business!", 9))
    return layout


def german_invoice() -> InvoiceLayout:
    """German invoice: Rechnung, dd.mm.yyyy, 1.234,56 €, MwSt 19 %, stacked header."""
    layout = InvoiceLayout()
    layout.add(
        Text(50, 60, "Müller & Söhne GmbH", 16),
        Text(50, 78, "Hauptstraße 12, 80331 München"),
        Text(50, 91, "USt-IdNr.: DE123456789"),
        Text(50, 104, "Tel.: +49 89 1234567"),
        Text(50, 150, "Rechnungsempfänger:", 10),
        Text(50, 164, "Schmidt Bau AG"),
        Text(50, 177, "Industrieweg 7"),
        Text(50, 190, "10115 Berlin"),
        Text(380, 150, "Rechnung", 20),
        Text(380, 175, "Rechnungsnummer: RE-2024-1187"),
        Text(380, 189, "Rechnungsdatum: 15.03.2024"),
        Text(380, 203, "Fällig am: 14.04.2024"),
    )
    items, y = _table([("Montagearbeiten", "8", "85,00 €", "680,00 €"),
                       ("Material Befestigungssatz", "12", "45,50 €", "546,00 €"),
                       ("Anfahrtspauschale", "1", "35,00 €", "35,00 €")],
                      250, [50, 330, 440, 545], ["Bezeichnung", "Menge", "Einzelpreis", "Gesamt"])
    layout.add(*items)
    y += 20
    for label, value in [("Nettobetrag", "1.261,00 €"), ("MwSt 19 %", "239,59 €"),
                         ("Gesamtbetrag", "1.500,59 €")]:
        layout.add(Text(380, y, label), Text(545, y, value, right=True))
        y += 16
    return layout


def french_invoice() -> InvoiceLayout:
    """French invoice: Facture N°, Total HT/TVA/TTC, space thousands separator."""
    layout = InvoiceLayout()
    layout.add(
        Text(50, 60, "Atelier Lumière SARL", 16),
        Text(50, 78, "8 rue des Lilas, 69002 Lyon"),
        Text(50, 91, "N° TVA : FR12345678901"),
        Text(380, 60, "FACTURE", 20),
        Text(380, 90, "Facture N° : F-2024-0315"),
        Text(380, 104, "Date de facture : 5 mars 2024"),
        Text(380, 118, "Date d'échéance : 4 avril 2024"),
        Text(50, 150, "Client :"),
        Text(50, 164, "Boulangerie Dupont"),
        Text(50, 177, "12 place Bellecour, 69002 Lyon"),
    )
    items, y = _table([("Conception graphique", "3", "400,00", "1 200,00"),
                       ("Impression affiches A2", "50", "12,40", "620,00")],
                      220, [50, 330, 440, 545], ["Désignation", "Qté", "Prix unitaire", "Montant HT"])
    layout.add(*items)
    y += 20
    for label, value in [("Total HT", "1 820,00 €"), ("TVA 20 %", "364,00 €"),
                         ("Total TTC", "2 184,00 €")]:
        layout.add(Text(380, y, label), Text(545, y, value, right=True))
        y += 16
    return layout


def stacked_header_invoice() -> InvoiceLayout:
    """Labels in a row with values on the line below; ISO dates; GBP; no tax."""
    layout = InvoiceLayout()
    layout.add(
        Text(50, 60, "Brightside Consulting Ltd", 16),
        Text(50, 78, "22 King's Road, London SW3 4RP"),
        Text(50, 120, "Invoice No."), Text(200, 120, "Date"), Text(330, 120, "Due Date"),
        Text(50, 134, "BC-7781"), Text(200, 134, "2024-02-01"), Text(330, 134, "2024-03-02"),
        Text(50, 170, "Invoice To:"),
        Text(50, 184, "Harbour Logistics plc"),
        Text(50, 197, "Dock 4, Southampton SO14 2AQ"),
    )
    items, y = _table([("Strategy workshop (2 days)", "2", "£1,500.00", "£3,000.00"),
                       (["Follow-up report and", "recommendations"], "1", "£750.00", "£750.00")],
                      240, [50, 330, 440, 545], ["Item", "Qty", "Rate", "Amount"])
    layout.add(*items)
    y += 20
    layout.add(Text(380, y, "Subtotal"), Text(545, y, "£3,750.00", right=True),
               Text(380, y + 16, "Amount Due"), Text(545, y + 16, "£3,750.00", right=True))
    return layout


def multipage_invoice() -> InvoiceLayout:
    """Line-item table continues on page 2 with a repeated header; totals on page 2."""
    layout = InvoiceLayout()
    layout.add(
        Text(50, 60, "Globex Supplies Inc.", 16),
        Text(380, 90, "Invoice #: GX-55120"),
        Text(380, 104, "Date: 2024-06-30"),
        Text(50, 130, "Sold To:"), Text(50, 144, "Initech Corp"),
    )
    rows1 = [(f"Widget type {i}", str(i), "10.00", f"{i * 10}.00") for i in range(1, 6)]
    items, _ = _table(rows1, 200, [50, 330, 440, 545], ["Description", "Quantity", "Price", "Total"])
    layout.add(*items)
    rows2 = [(f"Widget type {i}", str(i), "10.00", f"{i * 10}.00") for i in range(6, 9)]
    items, y = _table(rows2, 80, [50, 330, 440, 545], ["Description", "Quantity", "Price", "Total"])
    layout.add(*items, page=1)
    y += 20
    layout.add(Text(380, y, "Subtotal"), Text(545, y, "360.00", right=True),
               Text(380, y + 16, "Tax 10%"), Text(545, y + 16, "36.00", right=True),
               Text(380, y + 32, "Total USD"), Text(545, y + 32, "396.00", right=True), page=1)
    return layout


def receipt_invoice() -> InvoiceLayout:
    """Header-less receipt: rows are '<desc> <qty> <price> <amount>' without a table header."""
    layout = InvoiceLayout()
    layout.add(
        Text(50, 60, "Corner Hardware Store", 14),
        Text(50, 90, "Receipt No: R-99812"),
        Text(50, 104, "Date: 2024-05-04"),
        Text(50, 140, "Hammer 2 12.50 25.00"),
        Text(50, 154, "Box of screws 3 4.20 12.60"),
        Text(50, 168, "Paint brush 1 7.40 7.40"),
        Text(50, 200, "Total: EUR 45.00"),
    )
    return layout


# ---------------------------------------------------------------------------------------
# Simulated OCR documents (no Tesseract required)
# ---------------------------------------------------------------------------------------

def _layout_words(items: list[Text]):
    """Yield (x0, y0, x1, y1, word, size) in PDF points for each word of each Text item."""
    for item in items:
        x = item.x - _width(item.text, item.size) if item.right else item.x
        space = _width(" ", item.size)
        for word in item.text.split(" "):
            if not word:
                x += space
                continue
            w = _width(word, item.size)
            yield x, item.y - item.size * 0.8, x + w, item.y + item.size * 0.2, word, item.size
            x += w + space


def simulated_ocr_document(layout: InvoiceLayout, *, dpi: int = 200, confidence: float = 0.93,
                           word_confidence: dict[str, float] | None = None,
                           document_id: str = "doc_" + "1" * 32):
    """Build a DocumentRepresentation as if every page were scanned and OCR'd."""
    from app.schemas.document import DocumentRepresentation

    scale = dpi / 72.0
    overrides = word_confidence or {}
    pages = []
    for number, items in enumerate(layout.pages, start=1):
        words = []
        for x0, y0, x1, y1, text, _ in _layout_words(items):
            words.append({
                "text": text, "confidence": overrides.get(text, confidence),
                "bbox": {"x0": x0 * scale, "y0": y0 * scale, "x1": x1 * scale, "y1": y1 * scale},
                "extraction_method": "tesseract", "coordinate_space": "rendered_pixels"})
        pages.append({"page_number": number, "page_type": "scanned", "width": 595, "height": 842,
                      "ocr_text": " ".join(w["text"] for w in words),
                      "text": " ".join(w["text"] for w in words), "words": words,
                      "extraction_methods": ["tesseract"],
                      "rendered_image": f"page_{number}.png"})
    return DocumentRepresentation(document_id=document_id, filename="scanned.pdf",
                                  page_count=len(pages), source_type="scanned", pages=pages)


def hybrid_document(layout: InvoiceLayout, *, dpi: int = 200, document_id: str = "doc_" + "2" * 32):
    """Native words plus OCR words of the *same* text (as produced for hybrid pages)."""
    from app.schemas.document import DocumentRepresentation, WordEvidence

    ocr = simulated_ocr_document(layout, dpi=dpi)
    pages = []
    for page, ocr_page in zip(layout.pages, ocr.pages):
        native = [{"text": t, "confidence": None,
                   "bbox": {"x0": x0, "y0": y0, "x1": x1, "y1": y1},
                   "extraction_method": "native_pdf", "coordinate_space": "pdf_points"}
                  for x0, y0, x1, y1, t, _ in _layout_words(page)]
        pages.append(ocr_page.model_copy(update={
            "page_type": "hybrid",
            "words": [WordEvidence(**w) for w in native] + list(ocr_page.words),
            "extraction_methods": ["native_pdf", "tesseract"]}))
    return DocumentRepresentation(document_id=document_id, filename="hybrid.pdf",
                                  page_count=len(pages), source_type="hybrid", pages=pages)


def wholesale_invoice(overprint: bool = True) -> InvoiceLayout:
    """Distributor-style invoice reproducing real-world quirks:

    "Remit Payments to:" vendor block, header-row labels with values below ("Terms"),
    overprinted (fake-bold) text, many columns (Item Code/UPC/Unit/Pack/Extension),
    stray marks inside the table, "Continued Page" footers, a column "Totals" row and
    non-monetary totals ("Total Weight").
    """
    layout = InvoiceLayout()
    header = [
        Text(40, 50, "Remit Payments to:", 9),
        Text(40, 62, "Harbor Wholesale Inc.", 9),
        Text(40, 74, "500 Dock Street, Newark NJ 07105", 9),
        Text(430, 50, "INVOICE", 18),
        Text(430, 70, "Invoice #: HW-880121", 9),
        Text(430, 82, "Date: 7/16/2024", 9),
        Text(40, 110, "Sold To:", 9),
        Text(40, 122, "Lakeside Market LLC", 9),
        Text(40, 134, "12 Shore Ave, Bloomfield NJ 07003", 9),
        Text(40, 165, "Rep", 8), Text(110, 165, "PO Num", 8), Text(210, 165, "Terms", 8),
        Text(300, 165, "Ship Via", 8),
        Text(40, 177, "MAN", 8), Text(110, 177, "PO-7731", 8), Text(210, 177, "Net 30 Days", 8),
        Text(300, 177, "Ground", 8),
    ]
    layout.add(*header)
    if overprint:  # fake-bold: same text drawn twice, a hair apart
        layout.add(Text(40.3, 62.2, "Harbor Wholesale Inc.", 9), Text(430.3, 70.2, "Invoice #: HW-880121", 9))
    cols = dict(code=40, qty=125, desc=140, upc=330, unit=385, pack=420, price=480, ext=550)
    head = [Text(cols["code"], 0, "Item Code", 8), Text(cols["qty"], 0, "Qty", 8, right=True),
            Text(cols["desc"], 0, "Description", 8), Text(cols["upc"], 0, "UPC", 8),
            Text(cols["unit"], 0, "Unit", 8, right=True), Text(cols["pack"], 0, "Pack", 8, right=True),
            Text(cols["price"], 0, "Price", 8, right=True), Text(cols["ext"], 0, "Extension", 8, right=True)]

    def row(y, code, qty, desc, unit, pack, price, ext):
        return [Text(cols["code"], y, code, 8), Text(cols["qty"], y, qty, 8, right=True),
                Text(cols["desc"], y, desc, 8), Text(cols["upc"], y, "840180225967", 8),
                Text(cols["unit"], y, unit, 8, right=True), Text(cols["pack"], y, pack, 8, right=True),
                Text(cols["price"], y, price, 8, right=True), Text(cols["ext"], y, ext, 8, right=True)]

    def header_at(y):
        return [Text(t.x, y, t.text, t.size, t.right) for t in head]

    page1 = header_at(210)
    page1 += row(226, "*22596", "2", "PARTY BOWL 9.75 IN", "0.47", "24", "11.28", "22.56")
    page1 += [Text(cols["desc"], 236, "ASSORTED COLORS", 8)]
    page1 += row(250, "*22595", "1", "HALLOWEEN PAIL 9.5 IN", "0.69", "24", "16.56", "16.56")
    page1 += [Text(cols["code"], 260, "5", 8)]                      # stray mark
    page1 += row(272, "*36454", "3", "HOODED MASK ASSORTED", "0.35", "36", "12.60", "37.80")
    page1 += [Text(cols["code"], 300, "Continued Page: 1", 8)]
    layout.add(*page1)
    page2 = header_at(60)
    page2 += row(76, "*38514", "1", "WATER PITCHER 2 LITER", "0.95", "36", "34.20", "34.20")
    page2 += row(90, "*30396", "1", "BATTERIES 9V COPPERTOP", "2.80", "48", "134.40", "134.40")
    page2 += [Text(cols["code"], 120, "Totals", 8), Text(cols["qty"], 120, "8", 8, right=True),
              Text(cols["ext"], 120, "$245.52", 8, right=True)]
    page2 += [Text(40, 150, "Total Weight Lbs:", 8), Text(150, 150, "1,234.50", 8),
              Text(330, 150, "Shipping", 8), Text(550, 150, "$10.00", 8, right=True),
              Text(40, 162, "Total Volume Cbf:", 8), Text(150, 162, "84.61", 8),
              Text(330, 162, "Total Invoice Amount", 8), Text(550, 162, "$255.52", 8, right=True),
              Text(40, 200, "Customer agrees to the terms of this agreement and late fees of $50.00.", 7)]
    layout.add(*page2, page=1)
    return layout
