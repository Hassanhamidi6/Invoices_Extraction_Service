"""Field-level confidence adjustments and overall document confidence.

Confidence is a heuristic in [0, 0.99] (never 1.0) built from:
  extractor confidence × OCR text confidence × normalization certainty × trust,
  then agreement/conflict effects (consolidation) and cross-field validation here:
  * a passed arithmetic check moves each participating field halfway towards 0.99;
  * a failed arithmetic check multiplies participating fields by ``FAILED_CHECK_FACTOR``.
Scores are *not yet calibrated* against labeled data (planned with the eval set).
"""
import re

from app.extraction.fields import CRITICAL_FIELDS
from app.extraction.validation import ARITHMETIC_CHECKS, Finding
from app.schemas.invoice import ExtractedField, InvoiceData

MAX_CONFIDENCE = 0.99
FAILED_CHECK_FACTOR = 0.75
_ITEM_PATH = re.compile(r"line_items\[(\d+)\]\.(\w+)")


def resolve_field(invoice: InvoiceData, path: str) -> ExtractedField | None:
    match = _ITEM_PATH.fullmatch(path)
    if match:
        index, cell = int(match.group(1)), match.group(2)
        return getattr(invoice.line_items[index], cell) if index < len(invoice.line_items) else None
    obj = invoice
    for part in path.split("."):
        obj = getattr(obj, part, None)
        if obj is None:
            return None
    return obj if isinstance(obj, ExtractedField) else None


def apply_validation_adjustments(invoice: InvoiceData, findings: list[Finding]) -> None:
    passed: set[str] = set()
    failed: dict[str, str] = {}
    for finding in findings:
        if finding.code not in ARITHMETIC_CHECKS:
            continue
        for path in finding.fields:
            if finding.passed:
                passed.add(path)
            else:
                failed[path] = finding.code
    for path in passed - set(failed):
        fld = resolve_field(invoice, path)
        if fld is not None and fld.value is not None and fld.status in ("extracted", "derived"):
            fld.confidence = round(fld.confidence + (MAX_CONFIDENCE - fld.confidence) * 0.5, 4)
    for path, code in failed.items():
        fld = resolve_field(invoice, path)
        if fld is not None and fld.value is not None:
            fld.confidence = round(fld.confidence * FAILED_CHECK_FACTOR, 4)
            if code not in fld.issues:
                fld.issues.append(code)
    for index, item in enumerate(invoice.line_items):
        prefix = f"line_items[{index}]."
        cells = [c for c in (item.description, item.quantity, item.unit_price, item.amount)
                 if c.value is not None]
        if cells:  # an item is only as trustworthy as its weakest extracted cell
            item.confidence = round(min(c.confidence for c in cells), 4)
        item.issues = sorted(set(item.issues) | {code for p, code in failed.items()
                                                 if p.startswith(prefix)})


def overall_confidence(invoice: InvoiceData, error_count: int,
                       critical_fields: tuple[str, ...] = CRITICAL_FIELDS) -> float:
    scores = []
    for path in critical_fields:
        fld = resolve_field(invoice, path)
        scores.append(fld.confidence if fld is not None and fld.value is not None else 0.0)
    if invoice.line_items:
        scores.append(sum(i.confidence for i in invoice.line_items) / len(invoice.line_items))
    base = sum(scores) / len(scores) if scores else 0.0
    penalty = min(0.5, 0.1 * error_count)
    return round(max(0.0, min(MAX_CONFIDENCE, base * (1 - penalty))), 4)
