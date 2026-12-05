from datetime import date
from decimal import Decimal

from app.extraction.confidence import apply_validation_adjustments, overall_confidence
from app.extraction.review import ReviewPolicy
from app.extraction.validation import ValidationContext, run_validators
from app.schemas.invoice import (DateField, DecimalField, InvoiceData, LineItem, TextField)

TODAY = date(2024, 7, 1)


def D(value, conf=0.9):
    return DecimalField(value=Decimal(value), raw_value=value, confidence=conf, status="extracted")


def make_invoice(**amounts) -> InvoiceData:
    inv = InvoiceData(
        invoice_number=TextField(value="INV-1", confidence=0.95, status="extracted"),
        invoice_date=DateField(value=date(2024, 3, 1), confidence=0.95, status="extracted"),
        currency=TextField(value="EUR", confidence=0.95, status="extracted"))
    inv.vendor.name = TextField(value="ACME GmbH", confidence=0.9, status="extracted")
    for key, value in amounts.items():
        setattr(inv, key, D(value))
    return inv


def items(*rows):
    return [LineItem(line_number=i + 1, quantity=D(q), unit_price=D(p), amount=D(a), confidence=0.9)
            for i, (q, p, a) in enumerate(rows)]


def validate(inv):
    return run_validators(ValidationContext(invoice=inv, today=TODAY))


def codes(report, passed=None):
    return {c.code for c in report.checks if passed is None or c.passed is passed}


def test_consistent_invoice_passes_all_arithmetic():
    inv = make_invoice(subtotal="100.00", discount_total="10.00", tax_total="17.10",
                       tax_rate="19", shipping_total="5.00", total_amount="112.10")
    inv.line_items = items(("2", "25.00", "50.00"), ("1", "50.00", "50.00"))
    report, _ = validate(inv)
    assert report.passed
    assert {"TOTAL_RECONCILIATION", "LINE_ITEMS_SUM", "LINE_ITEM_ARITHMETIC",
            "TAX_RATE_CONSISTENCY"} <= codes(report, passed=True)
    assert not [i for i in report.issues if i.severity != "info"]


def test_total_mismatch_is_error_with_expected_and_actual():
    report, _ = validate(make_invoice(subtotal="100.00", tax_total="19.00", total_amount="129.00"))
    issue = next(i for i in report.issues if i.code == "TOTAL_RECONCILIATION")
    assert issue.severity == "error" and issue.expected == "119.00" and issue.actual == "129.00"
    assert report.passed is False


def test_missing_tax_is_explained():
    report, _ = validate(make_invoice(subtotal="100.00", total_amount="119.00"))
    issue = next(i for i in report.issues if i.code == "TOTAL_RECONCILIATION")
    assert "Tax amount was not found" in issue.message


def test_discount_already_in_subtotal_is_accepted():
    report, _ = validate(make_invoice(subtotal="90.00", discount_total="10.00", tax_total="0.00",
                                      total_amount="90.00"))
    assert "TOTAL_RECONCILIATION" in codes(report, passed=True)


def test_rounding_tolerance():
    report, _ = validate(make_invoice(subtotal="100.00", tax_total="19.01", total_amount="119.00"))
    assert "TOTAL_RECONCILIATION" in codes(report, passed=True)
    inv = make_invoice()
    inv.line_items = items(("3", "33.33", "100.00"))  # unit price displayed rounded
    report, _ = validate(inv)
    assert "LINE_ITEM_ARITHMETIC" in codes(report, passed=True)


def test_line_item_and_sum_mismatch():
    inv = make_invoice(subtotal="100.00", total_amount="100.00")
    inv.line_items = items(("2", "25.00", "60.00"), ("1", "50.00", "50.00"))
    report, _ = validate(inv)
    assert {"LINE_ITEM_ARITHMETIC", "LINE_ITEMS_SUM"} <= codes(report, passed=False)


def test_gross_line_amounts_recognized():
    inv = make_invoice(subtotal="100.00", tax_total="19.00", total_amount="119.00")
    inv.line_items = items(("1", "119.00", "119.00"))
    report, _ = validate(inv)
    assert "LINE_ITEMS_SUM" in codes(report, passed=True)
    assert any("include tax" in i.message for i in report.issues)


def test_tax_rate_and_amount_due_checks():
    report, _ = validate(make_invoice(subtotal="100.00", tax_rate="20", tax_total="19.00",
                                      total_amount="119.00", amount_paid="19.00", amount_due="90.00"))
    assert {"TAX_RATE_CONSISTENCY", "AMOUNT_DUE_CONSISTENCY"} <= codes(report, passed=False)


def test_date_checks():
    inv = make_invoice(total_amount="10.00")
    inv.due_date = DateField(value=date(2024, 2, 1), confidence=0.9, status="extracted")
    report, _ = validate(inv)
    assert "DUE_DATE_AFTER_INVOICE_DATE" in codes(report, passed=False)
    inv.invoice_date = DateField(value=date(2025, 1, 1), confidence=0.9, status="extracted")
    report, _ = validate(inv)
    assert "INVOICE_DATE_NOT_FUTURE" in codes(report, passed=False)


def test_required_fields_and_negative_total():
    inv = InvoiceData(total_amount=D("-5.00"))
    report, _ = validate(inv)
    missing = [i for i in report.issues if i.code == "REQUIRED_FIELD"]
    assert {f for i in missing for f in i.fields} == {"invoice_number", "invoice_date", "vendor.name"}
    assert "NON_NEGATIVE_TOTAL" in codes(report, passed=False)
    assert any(i.code == "CURRENCY_PRESENT" for i in report.issues)


def test_confidence_adjustments_from_validation():
    good = make_invoice(subtotal="100.00", tax_total="19.00", total_amount="119.00")
    _, findings = validate(good)
    apply_validation_adjustments(good, findings)
    assert good.total_amount.confidence > 0.9  # cross-validated → boosted
    bad = make_invoice(subtotal="100.00", tax_total="19.00", total_amount="129.00")
    _, findings = validate(bad)
    apply_validation_adjustments(bad, findings)
    assert bad.total_amount.confidence < 0.9 * 0.8
    assert "TOTAL_RECONCILIATION" in bad.total_amount.issues
    assert overall_confidence(good, 0) > overall_confidence(bad, 1)


def test_review_policy_reasons():
    inv = make_invoice(subtotal="100.00", tax_total="19.00", total_amount="129.00")
    inv.vendor.name.confidence = 0.5
    report, _ = validate(inv)
    decision = ReviewPolicy(confidence_threshold=0.8).decide(inv, report, [], [])
    reasons = {(r.code, r.field) for r in decision.reasons}
    assert decision.required
    assert ("LOW_CONFIDENCE", "vendor.name") in reasons
    assert any(code == "VALIDATION_FAILED" for code, _ in reasons)
    clean = make_invoice(subtotal="100.00", tax_total="19.00", total_amount="119.00")
    report, _ = validate(clean)
    assert ReviewPolicy().decide(clean, report, [], []).required is False
