"""Single entry point that turns a raw candidate string into a typed value."""
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.extraction.fields import FieldKind
from app.extraction.normalization.amounts import (parse_amount, parse_percentage,
                                                  parse_quantity)
from app.extraction.normalization.currency import normalize_currency
from app.extraction.normalization.dates import parse_date
from app.extraction.normalization.text import (clean_text, normalize_account_number,
                                               normalize_email, normalize_iban,
                                               normalize_identifier, normalize_phone,
                                               normalize_swift, normalize_tax_id)
from app.schemas.invoice import FormatHints

AMBIGUOUS_FACTOR = 0.7
IBAN_CHECKSUM_FAILED_FACTOR = 0.4


@dataclass
class NormalizedValue:
    value: Any
    confidence: float
    issues: list[str] = field(default_factory=list)
    currency: str | None = None


def _as_decimal(value: Any) -> Decimal | None:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, str)) and not isinstance(value, bool):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    if isinstance(value, float):
        return Decimal(str(value))
    return None


def _from_prenormalized(kind: FieldKind, value: Any) -> Any:
    if kind == FieldKind.DATE:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return date.fromisoformat(value)
            except ValueError:
                return None
        return None
    if kind in (FieldKind.AMOUNT, FieldKind.QUANTITY, FieldKind.PERCENT):
        return _as_decimal(value)
    return None


def normalize(kind: FieldKind, raw: str, hints: FormatHints,
              prenormalized: Any = None) -> NormalizedValue:
    """Normalize; ``value`` is None (with an issue code) when parsing fails."""
    if prenormalized is not None:
        converted = _from_prenormalized(kind, prenormalized)
        if converted is not None:
            return NormalizedValue(converted, 1.0)
    raw = raw or ""
    if kind == FieldKind.DATE:
        parsed = parse_date(raw, hints.date_order)
        if not parsed:
            return NormalizedValue(None, 0.0, ["UNPARSEABLE_DATE"])
        if parsed.ambiguous:
            return NormalizedValue(parsed.value, AMBIGUOUS_FACTOR, ["AMBIGUOUS_DATE_ORDER"])
        if parsed.used_hint:  # day/month order resolved by document-level evidence
            return NormalizedValue(parsed.value, max(hints.date_order_confidence, 0.75),
                                   ["DATE_ORDER_FROM_DOCUMENT_HINT"])
        return NormalizedValue(parsed.value, 1.0)
    if kind == FieldKind.AMOUNT:
        parsed = parse_amount(raw, hints.decimal_separator)
        if not parsed:
            return NormalizedValue(None, 0.0, ["UNPARSEABLE_AMOUNT"])
        issues = ["AMBIGUOUS_NUMBER_FORMAT"] if parsed.ambiguous else []
        return NormalizedValue(parsed.value, AMBIGUOUS_FACTOR if parsed.ambiguous else 1.0,
                               issues, parsed.currency)
    if kind == FieldKind.QUANTITY:
        parsed = parse_quantity(raw, hints.decimal_separator)
        if not parsed:
            return NormalizedValue(None, 0.0, ["UNPARSEABLE_QUANTITY"])
        value, ambiguous = parsed
        return NormalizedValue(value, AMBIGUOUS_FACTOR if ambiguous else 1.0,
                               ["AMBIGUOUS_NUMBER_FORMAT"] if ambiguous else [])
    if kind == FieldKind.PERCENT:
        value = parse_percentage(raw)
        return (NormalizedValue(value, 1.0) if value is not None
                else NormalizedValue(None, 0.0, ["UNPARSEABLE_PERCENT"]))
    if kind == FieldKind.CURRENCY:
        code, conf = normalize_currency(raw)
        return (NormalizedValue(code, conf) if code
                else NormalizedValue(None, 0.0, ["UNKNOWN_CURRENCY"]))
    if kind == FieldKind.IBAN:
        parsed = normalize_iban(raw)
        if not parsed:
            return NormalizedValue(None, 0.0, ["INVALID_IBAN"])
        iban, checksum_ok = parsed
        # A failed checksum usually means one misread character: keep the value so a
        # reviewer can see it, but with confidence low enough to force review.
        return (NormalizedValue(iban, 1.0) if checksum_ok
                else NormalizedValue(iban, IBAN_CHECKSUM_FAILED_FACTOR, ["IBAN_CHECKSUM_FAILED"]))
    normalizer = {
        FieldKind.IDENTIFIER: normalize_identifier,
        FieldKind.TAX_ID: normalize_tax_id,
        FieldKind.SWIFT: normalize_swift,
        FieldKind.ACCOUNT_NUMBER: normalize_account_number,
        FieldKind.EMAIL: normalize_email,
        FieldKind.PHONE: normalize_phone,
    }.get(kind)
    if normalizer:
        value = normalizer(raw)
        return (NormalizedValue(value, 1.0) if value
                else NormalizedValue(None, 0.0, [f"INVALID_{kind.value.upper()}"]))
    value = clean_text(raw)
    return NormalizedValue(value, 1.0) if value else NormalizedValue(None, 0.0, ["EMPTY_TEXT"])
