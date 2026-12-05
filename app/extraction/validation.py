"""Business-rule validation of an assembled invoice.

Each validator is a small, independent rule returning ``Finding`` objects (passed or
failed). Validators never modify values; failed arithmetic checks reduce confidence
and passed ones raise it (see ``confidence.apply_validation_adjustments``).
All arithmetic uses ``Decimal``. Tolerances absorb display rounding.
"""
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.extraction.fields import CRITICAL_FIELDS
from app.schemas.invoice import (InvoiceData, Severity, ValidationCheckResult, ValidationIssue,
                                 ValidationReport)

ARITHMETIC_CHECKS = {"LINE_ITEM_ARITHMETIC", "LINE_ITEMS_SUM", "TOTAL_RECONCILIATION",
                     "TAX_RATE_CONSISTENCY", "AMOUNT_DUE_CONSISTENCY"}


@dataclass
class Finding:
    code: str
    passed: bool
    fields: list[str]
    severity: Severity = "warning"
    message: str = ""
    expected: Decimal | date | None = None
    actual: Decimal | date | None = None


@dataclass
class ValidationContext:
    invoice: InvoiceData
    tolerance: Decimal = Decimal("0.02")
    today: date = field(default_factory=date.today)
    required_fields: tuple[str, ...] = CRITICAL_FIELDS


Validator = Callable[[ValidationContext], list[Finding]]


def get_path(invoice: InvoiceData, path: str):
    obj = invoice
    for part in path.split("."):
        obj = getattr(obj, part)
    return obj


def _val(invoice: InvoiceData, path: str):
    return get_path(invoice, path).value


def _close(a: Decimal, b: Decimal, tol: Decimal) -> bool:
    return abs(a - b) <= tol


def _fmt(value) -> str:
    return "null" if value is None else str(value)


def required_fields(ctx: ValidationContext) -> list[Finding]:
    findings = []
    for path in ctx.required_fields:
        fld = get_path(ctx.invoice, path)
        ok = fld.value is not None
        findings.append(Finding(
            "REQUIRED_FIELD", ok, [path], "error",
            "" if ok else f"Required field '{path}' is {'invalid' if fld.status == 'invalid' else 'missing'}."))
    if ctx.invoice.currency.value is None:
        findings.append(Finding("CURRENCY_PRESENT", False, ["currency"], "warning",
                                "Currency could not be determined."))
    return findings


def line_item_arithmetic(ctx: ValidationContext) -> list[Finding]:
    findings = []
    for i, item in enumerate(ctx.invoice.line_items):
        qty, price, amount = item.quantity.value, item.unit_price.value, item.amount.value
        if qty is None or price is None or amount is None:
            continue
        expected = (qty * price).quantize(Decimal("0.01"))
        tol = max(Decimal("0.01"), abs(qty) * Decimal("0.005"))
        ok = _close(expected, amount, tol)
        prefix = f"line_items[{i}]"
        findings.append(Finding(
            "LINE_ITEM_ARITHMETIC", ok, [f"{prefix}.quantity", f"{prefix}.unit_price", f"{prefix}.amount"],
            "warning", "" if ok else f"Line {item.line_number}: quantity × unit price ≠ amount.",
            expected, amount))
    return findings


def line_items_sum(ctx: ValidationContext) -> list[Finding]:
    inv = ctx.invoice
    amounts = [i.amount.value for i in inv.line_items]
    if not amounts or any(a is None for a in amounts):
        return []
    total = sum(amounts, Decimal(0))
    tol = ctx.tolerance + Decimal("0.005") * len(amounts)
    fields = [f"line_items[{i}].amount" for i in range(len(amounts))]
    subtotal = inv.subtotal.value
    if subtotal is not None:
        if _close(total, subtotal, tol):
            return [Finding("LINE_ITEMS_SUM", True, fields + ["subtotal"])]
        discount = inv.discount_total.value or Decimal(0)
        if discount and _close(total - discount, subtotal, tol):
            return [Finding("LINE_ITEMS_SUM", True, fields + ["subtotal", "discount_total"],
                            "info", "Subtotal is net of discount.")]
        grand = inv.total_amount.value
        if grand is not None and _close(total, grand, tol):
            return [Finding("LINE_ITEMS_SUM", True, fields + ["total_amount"], "info",
                            "Line amounts appear to include tax (sum equals grand total).")]
        return [Finding("LINE_ITEMS_SUM", False, fields + ["subtotal"], "warning",
                        "Sum of line-item amounts does not match the subtotal.", subtotal, total)]
    grand = inv.total_amount.value
    if grand is None:
        return []
    expected = (grand - (inv.tax_total.value or 0) - (inv.shipping_total.value or 0)
                + (inv.discount_total.value or 0))
    if _close(total, expected, tol) or _close(total, grand, tol):
        return [Finding("LINE_ITEMS_SUM", True, fields + ["total_amount"])]
    return [Finding("LINE_ITEMS_SUM", False, fields + ["total_amount"], "warning",
                    "Sum of line-item amounts is inconsistent with the invoice total.", expected, total)]


def total_reconciliation(ctx: ValidationContext) -> list[Finding]:
    inv = ctx.invoice
    subtotal, total = inv.subtotal.value, inv.total_amount.value
    if subtotal is None or total is None:
        return []
    discount = inv.discount_total.value or Decimal(0)
    tax = inv.tax_total.value or Decimal(0)
    shipping = inv.shipping_total.value or Decimal(0)
    parts = ["subtotal", "total_amount"] + [p for p, v in (("discount_total", inv.discount_total.value),
                                                            ("tax_total", inv.tax_total.value),
                                                            ("shipping_total", inv.shipping_total.value))
                                             if v is not None]
    expected = subtotal - discount + tax + shipping
    if _close(expected, total, ctx.tolerance):
        return [Finding("TOTAL_RECONCILIATION", True, parts)]
    if discount and _close(subtotal + tax + shipping, total, ctx.tolerance):
        return [Finding("TOTAL_RECONCILIATION", True, parts, "info",
                        "Discount appears to be already included in the subtotal.")]
    message = "subtotal − discount + tax + shipping ≠ total."
    if inv.tax_total.value is None and total > subtotal:
        message += " Tax amount was not found."
    return [Finding("TOTAL_RECONCILIATION", False, parts, "error", message, expected, total)]


def tax_rate_consistency(ctx: ValidationContext) -> list[Finding]:
    inv = ctx.invoice
    rate, tax, subtotal = inv.tax_rate.value, inv.tax_total.value, inv.subtotal.value
    if rate is None or tax is None or subtotal is None:
        return []
    item_rates = {i.tax_rate.value for i in inv.line_items if i.tax_rate.value is not None}
    if len(item_rates) > 1:
        return [Finding("TAX_RATE_CONSISTENCY", True, ["tax_rate"], "info",
                        "Multiple line-item tax rates; invoice-level rate check skipped.")]
    tol = ctx.tolerance + Decimal("0.01")
    bases = [subtotal, subtotal - (inv.discount_total.value or 0)]
    expected = (bases[0] * rate / 100).quantize(Decimal("0.01"))
    ok = any(_close((b * rate / 100).quantize(Decimal("0.01")), tax, tol) for b in bases)
    return [Finding("TAX_RATE_CONSISTENCY", ok, ["tax_rate", "tax_total", "subtotal"], "warning",
                    "" if ok else "Tax amount does not equal subtotal × tax rate.", expected, tax)]


def amount_due_consistency(ctx: ValidationContext) -> list[Finding]:
    inv = ctx.invoice
    total, paid, due = inv.total_amount.value, inv.amount_paid.value, inv.amount_due.value
    if total is None or due is None:
        return []
    expected = total - (paid or Decimal(0))
    ok = _close(expected, due, ctx.tolerance)
    return [Finding("AMOUNT_DUE_CONSISTENCY", ok, ["total_amount", "amount_due"]
                    + (["amount_paid"] if paid is not None else []), "warning",
                    "" if ok else "total − amount paid ≠ amount due.", expected, due)]


def date_consistency(ctx: ValidationContext) -> list[Finding]:
    inv = ctx.invoice
    issued, due = inv.invoice_date.value, inv.due_date.value
    findings = []
    if issued is not None:
        ok = issued <= ctx.today + timedelta(days=1)
        findings.append(Finding("INVOICE_DATE_NOT_FUTURE", ok, ["invoice_date"], "warning",
                                "" if ok else "Invoice date is in the future.", ctx.today, issued))
    if issued is not None and due is not None:
        ok = due >= issued
        findings.append(Finding("DUE_DATE_AFTER_INVOICE_DATE", ok, ["invoice_date", "due_date"], "error",
                                "" if ok else "Due date is before the invoice date.", issued, due))
    return findings


def sign_checks(ctx: ValidationContext) -> list[Finding]:
    total = ctx.invoice.total_amount.value
    if total is None:
        return []
    ok = total >= 0
    return [Finding("NON_NEGATIVE_TOTAL", ok, ["total_amount"], "warning",
                    "" if ok else "Total is negative (possible credit note).")]


def line_items_present(ctx: ValidationContext) -> list[Finding]:
    ok = bool(ctx.invoice.line_items)
    return [Finding("LINE_ITEMS_PRESENT", ok, ["line_items"], "info",
                    "" if ok else "No line items were extracted.")]


DEFAULT_VALIDATORS: list[Validator] = [
    required_fields, line_item_arithmetic, line_items_sum, total_reconciliation,
    tax_rate_consistency, amount_due_consistency, date_consistency, sign_checks,
    line_items_present,
]


def run_validators(ctx: ValidationContext, validators: list[Validator] | None = None
                   ) -> tuple[ValidationReport, list[Finding]]:
    findings = [f for v in (validators or DEFAULT_VALIDATORS) for f in v(ctx)]
    issues = [ValidationIssue(code=f.code, severity=f.severity, message=f.message, fields=f.fields,
                              expected=None if f.expected is None else _fmt(f.expected),
                              actual=None if f.actual is None else _fmt(f.actual))
              for f in findings if not f.passed or (f.severity == "info" and f.message)]
    checks = [ValidationCheckResult(code=f.code, passed=f.passed, fields=f.fields) for f in findings]
    passed = not any(not f.passed and f.severity == "error" for f in findings)
    return ValidationReport(passed=passed, issues=issues, checks=checks), findings
