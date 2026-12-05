"""End-to-end Phase 3 tests on realistic synthetic invoices (real PDFs → Phase 1/2 → rules)."""
from datetime import date
from decimal import Decimal

import pytest

from app.schemas.invoice import INVOICE_SCHEMA_VERSION
from tests import invoice_factory as factory
from tests.invoice_factory import Text

needs_unicode = pytest.mark.skipif(not factory.UNICODE_FONT_AVAILABLE,
                                   reason="No TrueType font available to render non-ASCII text.")


def _items(result):
    return [(i.description.value, i.quantity.value, i.unit_price.value, i.amount.value)
            for i in result.invoice.line_items]


def test_us_invoice_full_extraction(extract):
    r = extract(factory.us_invoice())
    inv = r.invoice
    assert r.schema_version == INVOICE_SCHEMA_VERSION
    assert r.status == "completed" and r.review.required is False
    assert inv.invoice_number.value == "INV-2024-0042"
    assert inv.invoice_date.value == date(2024, 3, 15)
    assert inv.due_date.value == date(2024, 4, 14)
    assert inv.payment_terms.value == "Net 30"
    assert inv.currency.value == "USD"
    assert inv.subtotal.value == Decimal("1250.00")
    assert inv.discount_total.value == Decimal("50.00")  # positive magnitude
    assert inv.tax_total.value == Decimal("96.00")
    assert inv.tax_rate.value == Decimal("8")
    assert inv.shipping_total.value == Decimal("25.00")
    assert inv.total_amount.value == Decimal("1321.00")
    assert inv.vendor.name.value == "Northwind Digital LLC"
    assert inv.vendor.email.value == "billing@northwinddigital.com"
    assert inv.vendor.tax_id.value == "941234567"
    assert inv.customer.name.value == "Contoso Retail Inc."
    assert inv.customer.address.value == "45 Lakeview Avenue, Chicago, IL 60601"
    assert inv.customer.email.value == "ap@contoso-retail.com"
    assert _items(r) == [
        ("Website design services", Decimal("10"), Decimal("95.00"), Decimal("950.00")),
        ("Hosting (annual plan)", Decimal("1"), Decimal("240.00"), Decimal("240.00")),
        ("Domain registration", Decimal("2"), Decimal("30.00"), Decimal("60.00")),
    ]
    assert r.validation.passed
    passed = {c.code for c in r.validation.checks if c.passed}
    assert {"TOTAL_RECONCILIATION", "LINE_ITEMS_SUM", "TAX_RATE_CONSISTENCY",
            "LINE_ITEM_ARITHMETIC"} <= passed
    assert r.provenance.format_hints.date_order == "MDY"


@needs_unicode
def test_eu_supplier_invoice_decimal_comma(extract):
    r = extract(factory.eu_supplier_invoice())
    inv = r.invoice
    assert r.status == "completed"
    assert inv.invoice_number.value == "RE-2024-1187"
    assert inv.invoice_date.value == date(2024, 3, 15)
    assert inv.due_date.value == date(2024, 4, 14)
    assert inv.currency.value == "EUR"
    assert (inv.subtotal.value, inv.tax_total.value, inv.total_amount.value) == (
        Decimal("1261.00"), Decimal("239.59"), Decimal("1500.59"))
    assert inv.tax_rate.value == Decimal("19")
    assert inv.vendor.name.value == "Müller & Söhne GmbH"
    assert inv.vendor.tax_id.value == "DE123456789"
    assert inv.vendor.phone.value == "+49891234567"
    assert inv.customer.name.value == "Schmidt Bau AG"
    assert _items(r)[1] == ("Mounting material kit", Decimal("12"), Decimal("45.50"), Decimal("546.00"))
    assert r.provenance.format_hints.decimal_separator == ","


@needs_unicode
def test_space_thousands_and_month_names(extract):
    r = extract(factory.space_thousands_invoice())
    inv = r.invoice
    assert r.status == "completed"
    assert inv.invoice_number.value == "F-2024-0315"
    assert inv.invoice_date.value == date(2024, 3, 5)
    assert inv.due_date.value == date(2024, 4, 4)
    assert (inv.subtotal.value, inv.tax_total.value, inv.total_amount.value) == (
        Decimal("1820.00"), Decimal("364.00"), Decimal("2184.00"))
    assert inv.vendor.tax_id.value == "FR12345678901"
    assert inv.customer.name.value == "Boulangerie Dupont"
    assert _items(r)[0] == ("Graphic design", Decimal("3"), Decimal("400.00"), Decimal("1200.00"))


@needs_unicode
def test_stacked_labels_multiline_description_and_derived_total(extract):
    r = extract(factory.stacked_header_invoice())
    inv = r.invoice
    assert inv.invoice_number.value == "BC-7781"
    assert inv.invoice_date.value == date(2024, 2, 1)
    assert inv.due_date.value == date(2024, 3, 2)
    assert inv.currency.value == "GBP"
    assert _items(r)[1][0] == "Follow-up report and recommendations"
    # No "Total" printed: derived from Amount Due, and clearly marked as derived.
    assert inv.total_amount.value == Decimal("3750.00")
    assert inv.total_amount.status == "derived" and inv.total_amount.method == "derived"
    assert "DERIVED_FROM_AMOUNT_DUE" in inv.total_amount.issues
    # Generic "Date" label read from the line below → honest lower confidence → review.
    assert inv.invoice_date.confidence < 0.8
    assert any(x.code == "LOW_CONFIDENCE" and x.field == "invoice_date" for x in r.review.reasons)


def test_multipage_table_continues_across_pages(extract):
    r = extract(factory.multipage_invoice())
    inv = r.invoice
    assert r.status == "completed"
    assert len(inv.line_items) == 8
    assert [i.line_number for i in inv.line_items] == list(range(1, 9))
    assert {i.evidence[0].page_number for i in inv.line_items} == {1, 2}
    assert inv.total_amount.value == Decimal("396.00")
    assert inv.total_amount.evidence[0].page_number == 2
    assert inv.currency.value == "USD"
    assert inv.customer.name.value == "Initech Corp"


def test_receipt_without_table_header_uses_row_fallback(extract):
    r = extract(factory.receipt_invoice())
    inv = r.invoice
    assert inv.invoice_number.value == "R-99812"
    assert inv.total_amount.value == Decimal("45.00") and inv.currency.value == "EUR"
    assert _items(r) == [
        ("Hammer", Decimal("2"), Decimal("12.50"), Decimal("25.00")),
        ("Box of screws", Decimal("3"), Decimal("4.20"), Decimal("12.60")),
        ("Paint brush", Decimal("1"), Decimal("7.40"), Decimal("7.40")),
    ]
    assert r.provenance.extractors[0].status == "succeeded"
    assert all(i.confidence < 0.8 for i in inv.line_items)  # fallback is less certain


def test_provenance_evidence_points_to_source(extract):
    r = extract(factory.us_invoice())
    ev = r.invoice.invoice_number.evidence[0]
    assert ev.page_number == 1
    assert ev.coordinate_space == "pdf_points" and ev.text_source == "native_pdf"
    assert ev.text == "INV-2024-0042" and ev.label == "Invoice Number"
    assert 370 < ev.bbox.x0 < ev.bbox.x1 < 595 and 80 < ev.bbox.y0 < ev.bbox.y1 < 100
    assert ev.ocr_confidence is None
    total = r.invoice.total_amount
    assert total.raw_value == "$1,321.00" and total.value == Decimal("1321.00")
    assert total.method == "rule" and total.extractor == "rule_based@1.0.0"
    item_ev = r.invoice.line_items[0].amount.evidence[0]
    assert item_ev.text == "$950.00"


def test_math_error_is_flagged_for_review(extract):
    r = extract(factory.us_invoice(total="$1,421.00"))
    assert r.status == "needs_review"
    issue = next(i for i in r.validation.issues if i.code == "TOTAL_RECONCILIATION")
    assert issue.severity == "error" and issue.expected == "1321.00" and issue.actual == "1421.00"
    assert any(x.code == "VALIDATION_FAILED" for x in r.review.reasons)
    assert "TOTAL_RECONCILIATION" in r.invoice.total_amount.issues
    assert r.invoice.total_amount.confidence < 0.8
    # The value itself is preserved exactly as printed - never "corrected".
    assert r.invoice.total_amount.value == Decimal("1421.00")


def test_line_item_arithmetic_error(extract):
    rows = [("Website design services", "10", "$95.00", "$960.00"),
            ("Hosting (annual plan)", "1", "$240.00", "$240.00"),
            ("Domain registration", "2", "$30.00", "$60.00")]
    r = extract(factory.us_invoice(rows=rows))
    bad = r.invoice.line_items[0]
    assert "LINE_ITEM_ARITHMETIC" in bad.issues and bad.confidence < r.invoice.line_items[1].confidence
    assert any(i.code == "LINE_ITEMS_SUM" for i in r.validation.issues)


def test_missing_fields_stay_null(extract):
    layout = factory.InvoiceLayout().add(
        Text(50, 60, "Some Company", 14),
        Text(50, 100, "Thanks for your order."),
        Text(380, 300, "Total"), Text(545, 300, "120.00", right=True))
    r = extract(layout)
    inv = r.invoice
    assert inv.total_amount.value == Decimal("120.00")
    for fld in (inv.invoice_number, inv.invoice_date, inv.due_date, inv.subtotal, inv.tax_total,
                inv.customer.name, inv.currency):
        assert fld.value is None and fld.status == "missing" and fld.confidence == 0
    assert inv.line_items == []
    assert r.status == "needs_review"
    missing = {x.field for x in r.review.reasons if x.code == "MISSING_REQUIRED_FIELD"}
    assert {"invoice_number", "invoice_date"} <= missing


def test_blank_document_produces_no_invented_data(pipeline, blank_pdf):
    r = pipeline.run(factory.document_from_pdf(blank_pdf))
    dumped = r.invoice.model_dump()
    assert all(v["value"] is None for k, v in dumped.items() if isinstance(v, dict) and "value" in v)
    assert r.invoice.line_items == []
    assert any(x.code == "NO_TEXT_EXTRACTED" for x in r.review.reasons)
    assert r.overall_confidence == 0


def test_conflicting_totals_are_detected(extract):
    layout = factory.us_invoice()
    layout.add(Text(50, 700, "Grand Total: $1,999.00"))
    r = extract(layout)
    conflict = next(c for c in r.conflicts if c.field == "total_amount")
    assert {c.value for c in conflict.candidates} == {"1321.00", "1999.00"}
    assert r.invoice.total_amount.alternatives
    assert r.status == "needs_review"


def test_simulated_scanned_invoice_uses_ocr_confidence(pipeline):
    doc = factory.simulated_ocr_document(factory.us_invoice(), word_confidence={"$1,321.00": 0.55})
    r = pipeline.run(doc)
    inv = r.invoice
    assert inv.invoice_number.value == "INV-2024-0042"
    assert inv.total_amount.value == Decimal("1321.00")
    ev = inv.total_amount.evidence[0]
    assert ev.coordinate_space == "rendered_pixels" and ev.text_source == "tesseract"
    assert ev.ocr_confidence == 0.55
    assert inv.total_amount.confidence < inv.subtotal.confidence
    assert any(x.field == "total_amount" and x.code == "LOW_CONFIDENCE" for x in r.review.reasons)
    assert len(inv.line_items) == 3


def test_hybrid_page_does_not_double_count(pipeline):
    r = pipeline.run(factory.hybrid_document(factory.us_invoice()))
    assert len(r.invoice.line_items) == 3
    assert r.conflicts == []
    assert r.invoice.total_amount.evidence[0].text_source == "native_pdf"


def test_result_is_json_serializable_with_string_money(extract):
    payload = extract(factory.us_invoice()).model_dump(mode="json")
    assert payload["invoice"]["total_amount"]["value"] == "1321.00"
    assert payload["invoice"]["invoice_date"]["value"] == "2024-03-15"
    assert payload["document"] is None


def test_wholesale_invoice_real_world_quirks(extract):
    """Regression test distilled from real distributor invoices (see invoice_factory)."""
    r = extract(factory.wholesale_invoice())
    inv = r.invoice
    assert inv.invoice_number.value == "HW-880121"
    assert inv.invoice_date.value == date(2024, 7, 16)
    assert inv.invoice_date.confidence >= 0.8          # unambiguous date: no hint penalty
    assert inv.payment_terms.value == "Net 30 Days"    # header-row label, value below
    assert inv.purchase_order_number.value == "PO-7731"
    assert inv.vendor.name.value == "Harbor Wholesale Inc."   # overprint de-duplicated
    assert inv.customer.name.value == "Lakeside Market LLC"
    assert inv.total_amount.value == Decimal("255.52")  # not "Total Weight" 1,234.50
    assert inv.shipping_total.value == Decimal("10.00")
    assert not [c for c in r.conflicts if c.field == "total_amount"]
    assert _items(r) == [
        ("PARTY BOWL 9.75 IN ASSORTED COLORS", Decimal("2"), Decimal("11.28"), Decimal("22.56")),
        ("HALLOWEEN PAIL 9.5 IN", Decimal("1"), Decimal("16.56"), Decimal("16.56")),
        ("HOODED MASK ASSORTED", Decimal("3"), Decimal("12.60"), Decimal("37.80")),
        ("WATER PITCHER 2 LITER", Decimal("1"), Decimal("34.20"), Decimal("34.20")),
        ("BATTERIES 9V COPPERTOP", Decimal("1"), Decimal("134.40"), Decimal("134.40")),
    ]
    assert "LINE_ITEMS_SUM" in {c.code for c in r.validation.checks if c.passed}
    assert r.status == "completed"
